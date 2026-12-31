// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Whether a change told object by object (scene_objects.h) makes the scene that its whole text makes: scene_objects_check <shader folder> <steps>.
// steps: a file of lines, each a word and what it takes, parted by tabs: new; load <scene>; apply <change> [<its lists>]; write <scene>;
// commit; touched <file>: every attribute that was given another value since the last commit, by which a preview knows what to make again.
#include "scene_objects.h"
#include <cstdio>
#include <fstream>
#include <iterator>
#include <memory>
#include <sstream>

int main(int argc, char** argv) {
    namespace rdl = scene_rdl2::rdl2;
    if (argc != 3) return 2;
    try {
        std::unique_ptr<rdl::SceneContext> scene;
        std::ifstream steps(argv[2], std::ios::binary);
        for (std::string line; std::getline(steps, line);) {
            std::vector<std::string> said;
            std::istringstream parts(line);
            for (std::string part; std::getline(parts, part, '\t');) said.push_back(part);
            if (said.empty()) continue;
            if (said[0] == "new") {
                scene = std::make_unique<rdl::SceneContext>();
                scene->setProxyModeEnabled(true);
                scene->setDsoPath(argv[1]);
            } else if (said[0] == "load")
                rdl::readSceneFromFile(said.at(1), *scene);
            else if (said[0] == "apply") {
                std::ifstream in(said.at(1), std::ios::binary);
                const std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
                if (!xpu2::interactive::objects::told(text)) throw std::runtime_error(said[1] + " is no such change");
                xpu2::interactive::objects::before(*scene, text);
                rdl::AsciiReader(*scene).fromString(text, "@change");
                if (said.size() > 2) rdl::readSceneFromFile(said[2], *scene);
            } else if (said[0] == "commit")
                scene->commitAllChanges();
            else if (said[0] == "touched") {
                std::ofstream out(said.at(1), std::ios::binary);
                for (auto it = scene->beginSceneObject(); it != scene->endSceneObject(); ++it) {
                    const rdl::SceneObject& object = *it->second;
                    if (!object.isDirty()) continue;
                    for (auto a = object.getSceneClass().beginAttributes(); a != object.getSceneClass().endAttributes(); ++a)
                        if (object.isAttributeSet(*a)) out << object.getName() << "\t" << (*a)->getName() << "\n";
                }
            } else if (said[0] == "write") {
                rdl::AsciiWriter writer(*scene);
                writer.setSkipDefaults(true);
                writer.toFile(said.at(1));
            } else
                throw std::runtime_error("unknown step " + said[0]);
        }
    } catch (const std::exception& e) {
        std::fprintf(stderr, "%s\n", e.what());
        return 1;
    }
    return 0;
}
