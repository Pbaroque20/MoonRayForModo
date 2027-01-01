// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// MR_doorman: a listener of the kit's let in to Modo through a door that hands on what it asked for and nothing else (moonray_modo/quit_release.py).
//
// Modo tells each of its listeners of everything: of every channel of every item that changes, of every command that is run. The kit's are Python, a dozen
// of them, and most wait for one kind of item or two commands. Each channel cost Modo's thread 20 to 35 millionths of a second for them to look and turn
// away: 25 to 40 thousandths at each step of 400 items moved, in any scene, with no preview open (2027-01-01). Here that ends at one look at the item's type
// or the command's name.
//
// Nothing of the scene is changed. Runs on whichever thread Modo tells its listeners on, and keeps nothing of what it is told.
#include <lx_command.hpp>
#include <lx_item.hpp>
#include <lx_listener.hpp>
#include <lxw_command.hpp>
#include <lxw_package.hpp>
#include <cstring>
#include <memory>
#include <string>
#include <vector>

namespace {
// What Modo tells of, as quit_release.py numbers it (ITEMS and COMMANDS there).
enum Item {
    SceneCreate, SceneDestroy, SceneFilename, SceneClear, ItemPreChange, ItemPostDelete, ItemAdd, ItemRemove, ItemParent, ItemChild, ItemAddChannel, ItemLocal,
    ItemName, ItemSource, ItemPackage, ChannelValue, LinkAdd, LinkRemBefore, LinkRemAfter, LinkSet, ChanLinkAdd, ChanLinkRemBefore, ChanLinkRemAfter, ChanLinkSet,
    ItemTag, ItemRemoveChannel, ItemChannelName, ItemChannelDefault, ItemChannelMinMax, ItemChannelType
};
enum Command {
    SystemReady, UndoLockout, CommandAdded, AliasAdded, AliasRemoved, ExecutePre, ExecuteResult, ExecutePost, BlockBegin, BlockEnd, BlockEndedPostMode, RefireBegin,
    RefireEnd, RefiringNext, PostModeBegin, PostModeEnd, PostModeRestart, PostModeUndoNext, UserUndo, UserRedo
};

// What a listener asked for: of which events, of items of which types (and those made of them) the channels, and which commands ("scene.save*": all that
// begin so). No types, or no names: all.
struct Wanted {
    unsigned long long events = 0;
    std::vector<LXtItemType> kinds;
    std::vector<std::string> names;

    bool of(int event) const { return (events >> event) & 1; }
    bool item(ILxUnknownID object) const {
        if (kinds.empty()) return true;
        CLxUser_Item held(object);
        if (!held.test()) return true;
        for (const LXtItemType kind : kinds)
            if (held.IsA(kind)) return true;
        return false;
    }
    bool command(ILxUnknownID object) const {
        if (names.empty()) return true;
        CLxUser_Command held(object);
        const char* name = nullptr;
        if (!held.test() || LXx_FAIL(held.Name(&name)) || !name) return true;
        for (const std::string& wanted : names) {
            const bool begins = !wanted.empty() && wanted.back() == '*';
            if (begins ? !std::strncmp(name, wanted.c_str(), wanted.size() - 1) : wanted == name) return true;
        }
        return false;
    }
};

class ItemDoor : public CLxImpl_SceneItemListener {
public:
    Wanted wanted;
    CLxLoc_SceneItemListener to;

#define HAND_ON(event) void sil_##event(ILxUnknownID of) override { if (wanted.of(event)) to.event(of); }
    HAND_ON(SceneCreate) HAND_ON(SceneDestroy) HAND_ON(SceneClear) HAND_ON(ItemPreChange) HAND_ON(ItemPostDelete) HAND_ON(ItemAdd) HAND_ON(ItemRemove)
    HAND_ON(ItemParent) HAND_ON(ItemChild) HAND_ON(ItemAddChannel) HAND_ON(ItemLocal) HAND_ON(ItemName) HAND_ON(ItemSource) HAND_ON(ItemPackage) HAND_ON(ItemTag)
    HAND_ON(ItemRemoveChannel)
#undef HAND_ON
    void sil_SceneFilename(ILxUnknownID scene, const char* name) override { if (wanted.of(SceneFilename)) to.SceneFilename(scene, name); }
    void sil_ChannelValue(const char* action, ILxUnknownID item, unsigned index) override {
        if (wanted.of(ChannelValue) && wanted.item(item)) to.ChannelValue(action, item, index);
    }
#define HAND_ON(event) void sil_##event(const char* graph, ILxUnknownID from, ILxUnknownID into) override { if (wanted.of(event)) to.event(graph, from, into); }
    HAND_ON(LinkAdd) HAND_ON(LinkRemBefore) HAND_ON(LinkRemAfter) HAND_ON(LinkSet)
#undef HAND_ON
#define HAND_ON(event) void sil_##event(const char* graph, ILxUnknownID from, unsigned a, ILxUnknownID into, unsigned b) override { if (wanted.of(event)) to.event(graph, from, a, into, b); }
    HAND_ON(ChanLinkAdd) HAND_ON(ChanLinkRemBefore) HAND_ON(ChanLinkRemAfter) HAND_ON(ChanLinkSet)
#undef HAND_ON
#define HAND_ON(event) void sil_##event(ILxUnknownID item, unsigned index) override { if (wanted.of(event)) to.event(item, index); }
    HAND_ON(ItemChannelName) HAND_ON(ItemChannelDefault) HAND_ON(ItemChannelMinMax) HAND_ON(ItemChannelType)
#undef HAND_ON
};

class CommandDoor : public CLxImpl_CmdSysListener {
public:
    Wanted wanted;
    CLxLoc_CmdSysListener to;

#define HAND_ON(event) void cmdsysevent_##event() override { if (wanted.of(event)) to.event(); }
    HAND_ON(SystemReady) HAND_ON(RefireBegin) HAND_ON(RefireEnd) HAND_ON(RefiringNext) HAND_ON(PostModeBegin) HAND_ON(PostModeEnd) HAND_ON(PostModeRestart)
    HAND_ON(PostModeUndoNext) HAND_ON(UserUndo) HAND_ON(UserRedo)
#undef HAND_ON
    void cmdsysevent_UndoLockout(int out) override { if (wanted.of(UndoLockout)) to.UndoLockout(out); }
    void cmdsysevent_CommandAdded(const char* name) override { if (wanted.of(CommandAdded)) to.CommandAdded(name); }
    void cmdsysevent_AliasAdded(const char* name, int over) override { if (wanted.of(AliasAdded)) to.AliasAdded(name, over); }
    void cmdsysevent_AliasRemoved(const char* name, int over) override { if (wanted.of(AliasRemoved)) to.AliasRemoved(name, over); }
    void cmdsysevent_ExecutePre(ILxUnknownID command, int type, int apart, int after) override {
        if (wanted.of(ExecutePre) && wanted.command(command)) to.ExecutePre(command, type, apart, after);
    }
    void cmdsysevent_ExecuteResult(ILxUnknownID command, int type, int apart, int after, int good) override {
        if (wanted.of(ExecuteResult) && wanted.command(command)) to.ExecuteResult(command, type, apart, after, good);
    }
    void cmdsysevent_ExecutePost(ILxUnknownID command, int apart, int after) override {
        if (wanted.of(ExecutePost) && wanted.command(command)) to.ExecutePost(command, apart, after);
    }
    void cmdsysevent_BlockBegin(ILxUnknownID block, int apart) override { if (wanted.of(BlockBegin)) to.BlockBegin(block, apart); }
    void cmdsysevent_BlockEnd(ILxUnknownID block, int apart, int dropped) override { if (wanted.of(BlockEnd)) to.BlockEnd(block, apart, dropped); }
    void cmdsysevent_BlockEndedPostMode(const char* name, int apart) override { if (wanted.of(BlockEndedPostMode)) to.BlockEndedPostMode(name, apart); }
};

// What makes doors of a kind, for as long as Modo runs.
template <class Door, class Interface> CLxPolymorph<Door>& maker() {
    static CLxPolymorph<Door>* const made = [] {
        auto* made = new CLxPolymorph<Door>;
        made->AddInterface(new Interface);
        return made;
    }();
    return *made;
}
// A door for a listener, put in. Null where it is no such listener or Modo does not take it.
template <class Door, class Interface> ILxUnknownID opened(ILxUnknownID listener, const Wanted& wanted) {
    CLxUser_ListenerService service;
    if (!service.m_loc) return nullptr;
    ILxUnknownID object = maker<Door, Interface>().Spawn();
    if (!object) return nullptr;
    Door* door = LXCWxOBJ(object, Door);
    door->wanted = wanted;
    if (!door->to.set(listener) || LXx_FAIL(service.AddListener(object))) {
        door->to.clear();
        lx::ObjRelease(object);
        return nullptr;
    }
    return object;
}
}  // namespace

// listener: the object that Modo would have been given (the address Python holds); commands: whether it listens to Modo's commands, or to a scene's items; events:
// a bit for each that it has something to do at; kinds: the item types whose channels it asks for; names: the commands, one to a line. The door, or null.
extern "C" __declspec(dllexport) void* MR_doorman(void* listener, int commands, unsigned long long events, const int* kinds, int count, const char* names) {
    try {
        if (!listener) return nullptr;
        Wanted wanted;
        wanted.events = events;
        for (int k = 0; k < count; ++k) wanted.kinds.push_back(LXtItemType(kinds[k]));
        for (const char* at = names ? names : ""; *at;) {
            const char* end = std::strchr(at, '\n');
            wanted.names.emplace_back(at, end ? std::size_t(end - at) : std::strlen(at));
            at = end ? end + 1 : "";
        }
        const auto object = static_cast<ILxUnknownID>(listener);
        return commands ? opened<CommandDoor, CLxIfc_CmdSysListener<CommandDoor>>(object, wanted) : opened<ItemDoor, CLxIfc_SceneItemListener<ItemDoor>>(object, wanted);
    } catch (...) {}
    return nullptr;
}
// Taken out again, and the listener let go of.
extern "C" __declspec(dllexport) void MR_doorman_out(void* door, int commands) {
    try {
        const auto object = static_cast<ILxUnknownID>(door);
        if (!object) return;
        CLxUser_ListenerService service;
        if (service.m_loc) service.RemoveListener(object);
        if (commands) LXCWxOBJ(object, CommandDoor)->to.clear();
        else LXCWxOBJ(object, ItemDoor)->to.clear();
        lx::ObjRelease(object);
    } catch (...) {}
}
