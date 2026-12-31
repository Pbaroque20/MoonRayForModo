// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// MR_surface_list: the surfaces Modo's render cache would list, worked out from a scene's items, the tags of its meshes'
// polygons and its Shader Tree. A reading whose meshes were all read straight from themselves (scene_meshes.cpp) needed the
// cache for this list alone, and making it has Modo evaluate all the geometry once more (7.4 s for Sponza's 118 meshes).
// The rules are the cache's own, as it was found to list (tools/probe_cl_surface_list.py holds the one against the other):
// - A mesh's surfaces in the scene's order of meshes, each followed by those of its visible instances, the last of them in the
//   scene's order first. Which of a mesh's surfaces comes first says nothing in Modo (it goes by where the names of their
//   materials lie in memory): here, and where the cache lists them (surface_list.py), they come by their tags.
// - A surface's layers: what is under the render item, from its first child up, and in a mask what is in it after it. A mask that
//   is not for the surface is left out with all it holds, and so is one that holds nothing for it. One that is off is listed.
//   A mask linked to items is for the first of them: for a mesh, for an instance's mesh, for every mesh where it is a group.
//   A folder is not listed, what is in it is.
// - Its UV maps: those its textures name, the topmost first, where they are on (a mask's opacity counts for nothing here). With
//   Motion Blur off on the render camera, then as many of the mesh's own as it has beside those named, counted from its first,
//   without those already there.
// Whatever may make a surface that these do not tell of is refused, with the reason; the plugin then has Modo make its cache.
// Read-only. Runs on Modo's main thread, where Python called it.
#include "guard.h"
#include "shader_stacks.h"
#include <lx_layer.hpp>
#include <lx_locator.hpp>
#include <lx_mesh.hpp>
#include <lx_tableau.hpp>
#include <lxidef.h>
#include <array>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <locale>
#include <memory>

using namespace mrstacks;

namespace {
// Three tags, as Python spells them (UTF-8): a surface's material, part and selection sets (one;another).
using Tags=std::array<std::string,3>;
struct Surface {Tags tags;std::vector<std::string> maps;};      // maps: the UV maps one kept from a reading before has
struct Known {int kept=0;std::vector<std::string> maps;std::vector<Surface> surfaces;};
struct Request {
    std::set<std::string> kinds;            // of item that make no surface of their own
    std::vector<std::string> beginnings;    // of such kinds' names
    std::vector<std::string> families;      // whose every kind makes none (lights, texture layers, clips)
    std::map<std::string,Known> meshes;
    std::set<std::string> split;            // what split the meshes in the reading before (List::splitting)
};

// "K\tkind...", "B\tbeginning...", "F\tfamily...", "O\tmark" for each of the reading before, "M\tmesh\tkept\tUV map..." (kept: 1 from
// the reading before, 2 read now) and after it "S\tmaterial\tpart\tpick\tUV map..." for each of its surfaces.
Request asked(const std::string& text) {
    Request made;Known* mesh=nullptr;
    for(const std::string& line:split(text,'\n')) {
        std::vector<std::string> held=split(line,'\t');
        if(held.empty()) continue;
        const std::string what=held[0];held.erase(held.begin());
        if(what=="K") made.kinds.insert(held.begin(),held.end());
        else if(what=="B") made.beginnings=held;
        else if(what=="F") made.families=held;
        else if(what=="O") made.split.insert(held.begin(),held.end());
        else if(what=="M" && held.size()>=2) {
            mesh=&made.meshes[held[0]];mesh->kept=std::stoi(held[1]);
            mesh->maps.assign(held.begin()+2,held.end());
        } else if(what=="S" && mesh) {
            held.resize(std::max<std::size_t>(3,held.size()));
            mesh->surfaces.push_back({{held[0],held[1],held[2]},{held.begin()+3,held.end()}});
        } else throw std::runtime_error("a line not known: "+line.substr(0,40));
    }
    for(auto& each:made.meshes)
        std::sort(each.second.surfaces.begin(),each.second.surfaces.end(),[](const Surface& a,const Surface& b) {return a.tags<b.tags;});
    return made;
}

struct Layer {
    std::string ident,kind,tag;
    bool mask=false,folder=false,on=true,everyone=true;
    std::string mesh;                       // the one mesh a mask is for, where not for every one
    std::vector<std::string> maps;          // the UV maps its textures name
    std::vector<Layer> inside;
};

class List {
    CLxUser_Scene& scene;
    CLxUser_SceneService service;
    CLxUser_ValueService values;
    Types types;
    Reader reader,opened;
    CLxUser_ItemGraph shadeLoc,source,members,listed;
    const Request& request;
    const bool blurred;
    LXtItemType locator=0,folder=0;
    std::vector<Layer> tree;
    std::map<std::string,std::vector<CLxUser_Item>> copies;     // each mesh's visible instances, in the scene's order
    std::map<std::string,bool> bare;                            // meshes asked whether they have no polygon
    std::set<std::string> unseen;                               // meshes no viewport shows, for whatever reason
    std::map<std::string,int> outermost;                        // the outermost Groups' places in the Groups list

public:
    List(CLxUser_Scene& scene,double time,double shutter,bool blurred,const Request& request)
        :scene(scene),types(service),request(request),blurred(blurred) {
        if(!scene.GetChannels(reader.chan,time) || !scene.GetChannels(opened.chan,shutter)) throw std::runtime_error("scene channels");
        if(!scene.GetGraph("shadeLoc",shadeLoc) || !scene.GetGraph("source",source) || !scene.GetGraph("itemGroups",members) ||
           !scene.GetGraph("groups",listed)) throw std::runtime_error("scene graphs");
        service.ItemTypeLookup("txtrLocator",&locator);service.ItemTypeLookup("shaderFolder",&folder);
        kinds();
        groups();
        hidden();
        layers();
        for(const auto& known:request.meshes) partial=partial || known.second.kept==1;
        instances();
    }
    int write(std::ostream& out);
    // Meshes of the reading before that are to be read again for the list to be right, or that it had not: where a tag of theirs
    // splits them now that did not then (a mask made for it), or the reverse, or a texture asks for a UV map they came without.
    std::set<std::string> again;
    bool partial=false;     // whether meshes are kept from the reading before
    // What splits meshes into surfaces: each mask that names a tag, after those it is in; of each its kind, tag and mesh.
    std::set<std::string> splitting() const {std::set<std::string> found;marks(tree,"",found);return found;}

private:
    static void marks(const std::vector<Layer>& held,const std::string& above,std::set<std::string>& found) {
        for(const Layer& each:held) {
            const std::string here=each.mask?above+'\x1e'+each.kind+'\x1f'+each.tag+'\x1f'+(each.everyone?"":each.mesh):above;
            if(each.mask && !each.tag.empty()) found.insert(here);
            marks(each.inside,here,found);
        }
    }
    // Every item of a kind that is known to make no surface, or a mesh or an instance, which are listed.
    void kinds() {
        std::vector<LXtItemType> families;
        for(const std::string& name:request.families) {LXtItemType type=0;if(LXx_OK(service.ItemTypeLookup(name.c_str(),&type))) families.push_back(type);}
        std::set<LXtItemType> fine{types.mesh,types.meshInst};
        const int count=scene.NItems(LXiTYPE_ANY);
        for(int i=0;i<count;++i) {
            CLxUser_Item item;
            if(!scene.GetItem(LXiTYPE_ANY,unsigned(i),item)) throw std::runtime_error("an item unavailable");
            const LXtItemType type=item.Type();
            if(fine.count(type)) continue;
            const char* spelled=nullptr;service.ItemTypeName(type,&spelled);
            const std::string name=spelled?spelled:"";
            bool known=request.kinds.count(name)>0;
            for(const std::string& start:request.beginnings) known=known || (!start.empty() && name.compare(0,start.size(),start)==0);
            // (Its no is LXe_FALSE, which LXx_OK takes for a success.)
            for(const LXtItemType family:families) known=known || service.ItemTypeTest(type,family)==LXe_TRUE;
            if(!known) throw std::runtime_error("an item that may make a surface: "+(name.empty()?ident(item):name));
            fine.insert(type);
        }
    }
    // A channel's text, or the name of what it is set to, as Python's channel.get() gives it; '' where the item has none such.
    std::string named(CLxUser_Item& item,const char* name) {
        unsigned index=0,type=0;std::string value;
        if(LXx_FAIL(item.ChannelLookup(name,&index))) return value;
        item.ChannelType(index,&type);
        if(type==LXiCHANTYPE_STORAGE) {reader.chan.GetString(item,index,value);return value;}
        const LXtTextValueHint* names=nullptr;char held[64]="";
        if(LXx_OK(item.ChannelIntHint(index,&names)) && names && LXx_OK(values.TextHintEncode(reader.chan.IValue(item,index),names,held,sizeof held))) value=held;
        return value;
    }
    std::string mapped(CLxUser_Item& place) {return named(place,"projType")=="uv"?named(place,"uvMap"):"";}
    double number(CLxUser_Item& item,const char* name,double missing) {
        unsigned index=0;
        return LXx_FAIL(item.ChannelLookup(name,&index))?missing:reader.chan.FValue(item,index);
    }
    Layer layer(CLxUser_Item& item,bool on) {
        Layer made;
        made.ident=ident(item);made.mask=item.Type()==types.mask;made.folder=item.Type()==folder;
        const bool shown=on && reader.truth(item,"enable",true) && reader.truth(item,"render",true);
        made.on=shown && number(item,"opacity",1.0)!=0.0;
        const unsigned links=shadeLoc.Forward(item);
        if(made.mask) {
            made.kind=tagKind(reader.text(item,made.ident,"ptyp"));made.tag=reader.text(item,made.ident,"ptag");
            if(!made.tag.empty() && made.kind!="" && made.kind!="material" && made.kind!="part" && made.kind!="pick" && made.kind!="selection set")
                throw std::runtime_error("a group mask by "+made.kind);
        }
        for(unsigned i=0;i<links;++i) {
            CLxUser_Item to;
            if(!shadeLoc.Forward(item,i,to)) continue;
            if(to.Type()==locator) {
                if(!made.mask) {const std::string name=mapped(to);if(!name.empty()) made.maps.push_back(name);}
                continue;
            }
            if(!made.mask || !made.everyone) continue;
            const LXtItemType type=to.Type();
            if(type==types.groupLocator || type==types.group) break;
            std::set<std::string> met;
            while(to.Type()==types.meshInst && met.insert(ident(to)).second) {
                CLxUser_Item next;
                if(source.Forward(to)!=1 || !source.Forward(to,0,next)) throw std::runtime_error("an instance of nothing");
                to=next;
            }
            if(to.Type()!=types.mesh) throw std::runtime_error("a group mask for an item that is no mesh");
            made.everyone=false;made.mesh=ident(to);
        }
        unsigned count=0;item.SubCount(&count);
        for(unsigned i=0;i<count;++i) {CLxUser_Item child;if(item.GetSubItem(i,child)) made.inside.push_back(layer(child,shown));}
        return made;
    }
    void layers() {
        if(scene.NItems(types.polyRender)!=1) throw std::runtime_error("not one Render item");
        CLxUser_Item render;
        if(!scene.GetItem(types.polyRender,0u,render)) throw std::runtime_error("the Render item unavailable");
        unsigned count=0;render.SubCount(&count);
        for(unsigned i=0;i<count;++i) {CLxUser_Item child;if(render.GetSubItem(i,child)) tree.push_back(layer(child,true));}
        // Modo lists some surfaces a Shader that hangs in no tree but is linked to a group (seen in one old scene).
        for(int i=0,shaders=scene.NItems(types.defaultShader);i<shaders;++i) {
            CLxUser_Item shader,parent;
            if(scene.GetItem(types.defaultShader,unsigned(i),shader) && !shader.GetParent(parent) && shadeLoc.Forward(shader))
                throw std::runtime_error("a Shader outside the Shader Tree");
        }
        fur(tree);
    }
    // Fur is surfaces of its own.
    void fur(const std::vector<Layer>& held) {
        for(const Layer& each:held) {
            CLxUser_Item item;const char* name=nullptr;
            if(!each.mask && scene.GetItemByIdent(each.ident.c_str(),item) && LXx_OK(service.ItemTypeName(item.Type(),&name)) && name && std::string(name)=="furMaterial")
                throw std::runtime_error("fur");
            fur(each.inside);
        }
    }
    // Modo's Hide commands (hide.sel) change no channel, and its cache leaves out what they hid. Whether one was run in this
    // scene the plugin knows (changes.py); a mesh that no viewport shows though its channels say so was hidden too.
    void hidden() {
        CLxUser_LayerService layers;
        unsigned count=0;
        if(LXx_FAIL(layers.SetScene(scene)) || LXx_FAIL(layers.Count(&count))) return;
        for(unsigned i=0;i<count;++i) {
            void* object=nullptr;int flags=0;CLxUser_Item item;
            if(LXx_OK(layers.Flags(i,&flags)) && !flags && LXx_OK(layers.Item(i,&object)) && item.take(object)) unseen.insert(ident(item));
        }
    }
    // Whether Modo renders an item, as host.render_visible says: its own Render, Yes or No, or else that of a Group it is in; at
    // Default an item renders as it is shown, unless by its own Visible, at Default too, something above it is hidden with its
    // children.
    bool visible(CLxUser_Item item) {
        std::string render=named(item,"render");
        if(render!="on" && render!="off") render=group(item,"render");
        if(render=="on" || render=="off") return render=="on";
        const std::string shown=named(item,"visible"),name=ident(item);
        if(shown=="off" || shown=="allOff") return false;
        // (A Group's own Visible hides what is in it in the viewports alone.)
        const bool by_command=unseen.count(name) && group(item,"visible")!="off";
        if(shown!="on")
            for(CLxUser_Item up;item.GetParent(up);item=up) if(named(up,"visible")=="allOff") return false;
        if(by_command) throw std::runtime_error("a mesh hidden by a command: "+name);
        return true;
    }
    // What the Groups an item is in say on a channel, "on" or "off", or "" (host._said_by_groups).
    std::string group(CLxUser_Item& item,const char* channel) {
        std::string found;int first=0;
        for(unsigned i=0,count=members.Reverse(item);i<count;++i) {
            CLxUser_Item each,up;std::string said;
            if(!members.Reverse(item,i,each) || each.Type()!=types.group) continue;
            for(;;each=up) {
                const std::string own=said.empty()?named(each,channel):"";
                if(own=="on" || own=="off") said=own;
                if(!each.GetParent(up)) break;
            }
            if(said.empty()) continue;
            const auto place=outermost.find(ident(each));
            const int at=place==outermost.end()?-1:place->second;
            if(found.empty() || at<first) {found=said;first=at;}
        }
        return found;
    }
    void groups() {
        LXtItemType own=0;CLxUser_Item root,each;
        if(LXx_FAIL(service.ItemTypeLookup("scene",&own)) || !scene.GetItem(own,0u,root)) return;
        for(unsigned i=0,count=listed.Forward(root);i<count;++i) if(listed.Forward(root,i,each)) outermost[ident(each)]=int(i);
    }
    // The kept meshes some of whose polygons bear a tag that splits otherwise than it did.
    void split_otherwise() {
        const std::set<std::string> now=splitting();
        std::map<LXtID4,std::set<std::string>> tags;
        const auto changed=[&](const std::set<std::string>& some,const std::set<std::string>& others) {
            for(const std::string& mark:some) {
                if(others.count(mark)) continue;
                std::vector<std::string> named=split(split(mark,'\x1e').back(),'\x1f');
                named.resize(3);
                tags[named[0]==""||named[0]=="material"?LXi_PTAG_MATR:named[0]=="part"?LXi_PTAG_PART:LXi_PTAG_PICK].insert(named[1]);
            }
        };
        changed(now,request.split);changed(request.split,now);
        if(tags.empty()) return;
        for(const auto& known:request.meshes) {
            if(known.second.kept!=1) continue;
            CLxUser_Item item;CLxUser_MeshFilter filter;CLxUser_Mesh mesh;
            if(!scene.GetItemByIdent(known.first.c_str(),item)) continue;
            bool bears=!reader.chan.Object(item,LXsICHAN_MESH_MESH,filter) || !filter.GetMesh(mesh);
            for(auto kind=tags.begin();!bears && kind!=tags.end();++kind)
                for(unsigned i=0,count=mesh.PTagCount(kind->first);!bears && i<count;++i) {
                    const char* spelled=nullptr;
                    if(LXx_FAIL(mesh.PTagByIndex(kind->first,i,&spelled)) || !spelled) continue;
                    for(const std::string& tag:kind->first==LXi_PTAG_PICK?split(spelled,';'):std::vector<std::string>{spelled})
                        // (Letters past ASCII may be spelled either way there: read again.)
                        bears=bears || kind->second.count(tag) || std::any_of(tag.begin(),tag.end(),[](char c) {return static_cast<unsigned char>(c)>127;});
                }
            if(bears) again.insert(known.first);
        }
    }
    // A mesh Modo renders that has no polygon, evaluated: no surface of it is listed.
    bool empty(CLxUser_Item& item) {
        const std::string name=ident(item);
        const auto known=bare.find(name);
        if(known!=bare.end()) return known->second;
        CLxUser_MeshFilter filter;CLxUser_Mesh mesh;unsigned count=1;
        if(reader.chan.Object(item,LXsICHAN_MESH_MESH,filter) && filter.GetMesh(mesh) && LXx_FAIL(mesh.PolygonCount(&count))) count=1;
        return bare[name]=count==0;
    }
    void instances() {
        for(int i=0,count=scene.NItems(types.meshInst);i<count;++i) {
            CLxUser_Item item,of;
            if(!scene.GetItem(types.meshInst,unsigned(i),item)) throw std::runtime_error("an instance unavailable");
            if(!visible(item)) continue;
            if(source.Forward(item)!=1 || !source.Forward(item,0,of) || of.Type()!=types.mesh) throw std::runtime_error("an instance of no mesh");
            const std::string mesh=ident(of);
            // (Where the others are kept, one that is shown again is asked for below, with the meshes to be read again.)
            if(!request.meshes.count(mesh) && !empty(of) && !(partial && visible(of))) throw std::runtime_error("an instance of a mesh not read: "+mesh);
            copies[mesh].push_back(item);
        }
    }
    static bool bears(const Layer& mask,const Tags& tags) {
        if(mask.tag.empty()) return true;
        if(mask.kind=="" || mask.kind=="material") return mask.tag==tags[0];
        if(mask.kind=="part") return mask.tag==tags[1];
        const std::vector<std::string> sets=split(tags[2],';');
        return std::find(sets.begin(),sets.end(),mask.tag)!=sets.end();
    }
    // Those of the layers that Modo lists with a surface of these tags of this mesh.
    void over(const std::vector<Layer>& held,const std::string& mesh,const Tags& tags,std::vector<const Layer*>& found) const {
        for(const Layer& each:held) {
            if(each.mask && (!bears(each,tags) || (!each.everyone && each.mesh!=mesh))) continue;
            if(each.folder) {over(each.inside,mesh,tags,found);continue;}
            const std::size_t before=found.size();
            found.push_back(&each);
            over(each.inside,mesh,tags,found);
            if(each.mask && found.size()==before+1) found.pop_back();
        }
    }
    std::vector<std::string> maps(const std::vector<const Layer*>& found,const std::vector<std::string>& own) const {
        std::vector<std::string> made;
        const auto has=[](const std::vector<std::string>& held,const std::string& name) {return std::find(held.begin(),held.end(),name)!=held.end();};
        for(auto each=found.rbegin();each!=found.rend();++each)
            if((*each)->on) for(const std::string& name:(*each)->maps) if(!has(made,name)) made.push_back(name);
        if(blurred) return made;
        std::size_t left=own.size();
        for(const std::string& name:made) left-=has(own,name)?1:0;
        for(std::size_t i=0;i<left;++i) if(!has(made,own[i])) made.push_back(own[i]);
        return made;
    }
    void place(std::ostream& out,CLxUser_Item& item) {
        CLxUser_Locator held;LXtMatrix turned;LXtVector at;
        if(!held.set(item) || LXx_FAIL(held.WorldTransform(opened.chan,turned,at))) throw std::runtime_error("an item's place");
        // The item's own place, wherever its pivot is, as Pivots (render_cache.cpp) has the cache's.
        out<<'[';
        for(int r=0;r<3;++r) for(int c=0;c<3;++c) if(!std::isfinite(turned[c][r]) || !std::isfinite(at[c])) throw std::runtime_error("an item nowhere");
        for(int r=0;r<3;++r) {for(int c=0;c<3;++c) out<<turned[c][r]<<',';out<<"0,";}
        out<<at[0]<<','<<at[1]<<','<<at[2]<<",1]";
    }
};

void text(std::ostream& out,const std::string& value) {
    out<<'"';
    for(const unsigned char c:value) {
        if(c=='"' || c=='\\') out<<'\\'<<char(c);
        else if(c<32) {static const char hex[]="0123456789abcdef";out<<"\\u00"<<hex[c>>4]<<hex[c&15];}
        else out<<char(c);
    }
    out<<'"';
}

// What write_snapshot (render_cache.cpp) writes, for the kit to read alike; the count of surfaces.
int List::write(std::ostream& out) {
    std::ostringstream kept;kept.imbue(std::locale::classic());
    int count=0;
    if(partial) split_otherwise();
    out<<"{\"surfaces\":[";
    const auto surface=[&](CLxUser_Item& item,const std::string& name,int of,int copy,const Tags& tags,const std::string& layers) {
        if(count) out<<',';
        out<<"{\"id\":"<<count<<",\"source_id\":"<<of<<",\"source_item\":";text(out,name);
        out<<",\"instance_index\":"<<copy<<",\"instanced\":"<<(copy<0?0:1)<<",\"source_instanced\":0,\"material\":";text(out,tags[0]);
        out<<",\"part\":";text(out,tags[1]);out<<",\"matrix\":";place(out,item);
        out<<",\"visibility\":[1,1,1,1,1,1],\"layers\":["<<layers<<"]}";
        ++count;
    };
    for(int m=0,meshes=scene.NItems(types.mesh);m<meshes;++m) {
        CLxUser_Item item;
        if(!scene.GetItem(types.mesh,unsigned(m),item)) throw std::runtime_error("a mesh unavailable");
        if(item.Type()!=types.mesh) continue;
        const std::string name=ident(item);
        const auto known=request.meshes.find(name);
        const bool shown=visible(item);
        if(known==request.meshes.end()) {
            if(shown && !empty(item)) {
                if(!partial) throw std::runtime_error("a mesh not read: "+name);
                again.insert(name);
            }
            continue;
        }
        if(!shown) {
            // Not rendered, but its instances are: Modo lists those by themselves.
            if(copies.count(name)) throw std::runtime_error("instances of a hidden mesh: "+name);
            if(known->second.kept==1) continue;     // no longer rendered
            throw std::runtime_error("a mesh read that is not rendered: "+name);
        }
        for(const Surface& each:known->second.surfaces) {
            const Tags& tags=each.tags;
            std::vector<const Layer*> found;
            over(tree,name,tags,found);
            std::ostringstream listed;
            for(std::size_t i=0;i<found.size();++i) {if(i) listed<<',';text(listed,found[i]->ident);}
            const int own=count;
            surface(item,name,own,-1,tags,listed.str());
            std::vector<CLxUser_Item>& held=copies[name];
            for(std::size_t i=held.size();i--;) surface(held[i],ident(held[i]),own,int(i),tags,listed.str());
            if(kept.tellp()>0) kept<<',';
            kept<<'"'<<own<<"\":{\"kept\":"<<known->second.kept<<",\"item\":";text(kept,name);
            kept<<",\"material\":";text(kept,tags[0]);kept<<",\"part\":";text(kept,tags[1]);kept<<",\"pick\":";text(kept,tags[2]);
            // Place, its own before any change, normal and velocity; then two numbers a map, and its direction.
            kept<<",\"features\":[";
            static const char* const always[4]={"pos","opos","norm","vel"};
            for(int i=0;i<4;++i) kept<<(i?",":"")<<"{\"type\":"<<unsigned(LXiTBLX_BASEFEATURE)<<",\"offset\":"<<3*i<<",\"name\":\""<<always[i]<<"\"}";
            int offset=12;
            const std::vector<std::string> named=maps(found,known->second.maps);
            if(known->second.kept==1 && named!=each.maps) again.insert(name);
            for(const std::string& map:named) {
                kept<<",{\"type\":"<<unsigned(LXi_VMAP_TEXTUREUV)<<",\"offset\":"<<offset<<",\"name\":";text(kept,map);
                kept<<"},{\"type\":"<<unsigned(LXiTBLX_DPDU)<<",\"offset\":"<<offset+2<<",\"name\":";text(kept,map);kept<<'}';
                offset+=8;
            }
            kept<<"]}";
        }
    }
    out<<"],\"prototypes\":{"<<kept.str()<<'}';
    return count;
}
}

// object: the scene. time: what is read of it now; shutter: when the cache would place its surfaces (evaluated.shutter_open);
// blurred: the render camera's Motion Blur; held: what is known of the scene (asked, above).
// The list, as text that begins with '{', or why there is none; {"_again": [mesh...]} where some must be read again for it.
extern "C" __declspec(dllexport) const char* MR_surface_list(void* object,double time,double shutter,int blurred,const char* held) {
    static thread_local std::string given;
    try {
        const auto began=std::chrono::steady_clock::now();
        CLxUser_Scene scene;
        if(!scene.set(reinterpret_cast<ILxUnknownID>(object))) throw std::runtime_error("no scene");
        const Request request=asked(held?held:"");
        std::ostringstream out;out.imbue(std::locale::classic());out<<std::setprecision(9);
        std::unique_ptr<List> made;
        modo::within([&] {made=std::make_unique<List>(scene,time,shutter,blurred!=0,request);made->write(out);},"List the surfaces");
        List& list=*made;
        const auto names=[](std::ostream& to,const std::set<std::string>& held) {
            const char* before="";
            for(const std::string& each:held) {to<<before;text(to,each);before=",";}
        };
        if(!list.again.empty()) {
            std::ostringstream told;told<<"{\"_again\":[";names(told,list.again);told<<"]}";
            given=told.str();
            return given.c_str();
        }
        const double spent=std::chrono::duration<double>(std::chrono::steady_clock::now()-began).count();
        out<<",\"_split\":[";names(out,list.splitting());
        out<<"],\"not_as_read\":{},\"timing\":[0,"<<spent<<",0],\"handing\":[0,0,0],\"skipped\":0,\"skipped_where\":\"\"}";
        given=out.str();
    } catch(const std::exception& error) {
        given=error.what();
    }
    return given.c_str();
}
