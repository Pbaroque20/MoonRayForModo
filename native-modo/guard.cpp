// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// guard.h's call: moonray.adapter.call, a command that makes the call waiting for it. Quiet and internal: it stands in no
// history and no list, has no part in Undo, and run by itself does nothing.
#include "guard.h"
#include <lx_command.hpp>
#include <lx_message.hpp>
#include <lx_plugin.hpp>
#include <lx_wrap.hpp>
#include <lxw_command.hpp>
#include <lxw_value.hpp>
#include <windows.h>

namespace {
constexpr const char* NAME = "moonray.adapter.call";

struct Waiting {
    void (*work)(void*);
    void* with;
    bool begun = false, back = false;
};
Waiting* waiting = nullptr;
bool registered = false;

class Call : public CLxImpl_Command, public CLxImpl_Attributes {
    CLxUser_Message message;

public:
    Call() {
        CLxUser_MessageService service;
        service.NewMessage(message);
    }
    LxResult cmd_Flags(unsigned int* flags) override {
        *flags = LXfCMD_QUIET | LXfCMD_INTERNAL | LXfCMD_SELECTIONLESS;
        return LXe_OK;
    }
    LxResult cmd_Enable(ILxUnknownID) override { return waiting ? LXe_OK : LXe_CMD_DISABLED; }
    LxResult cmd_Message(void** made) override { return message.get(made) ? LXe_OK : LXe_NOTFOUND; }
    void cmd_Execute(unsigned int) override {
        Waiting* const own = waiting;
        if (!own || own->begun) return;
        own->begun = true;
        own->work(own->with);
        own->back = true;
    }
};
}

void modo::register_call() {
    auto* server = new CLxPolymorph<Call>;
    server->AddInterface(new CLxIfc_Command<Call>);
    server->AddInterface(new CLxIfc_Attributes<Call>);
    lx::AddServer(NAME, server);
    registered = true;
}

bool modo::came_back(void (*work)(void*), void* with) {
    Waiting own{work, with};
    // (No command while a mouse button is held, in the middle of a drag: what is read then was read before, at rest.)
    const bool held = (GetAsyncKeyState(VK_LBUTTON) | GetAsyncKeyState(VK_RBUTTON) | GetAsyncKeyState(VK_MBUTTON)) & 0x8000;
    if (registered && !waiting && !held) {
        waiting = &own;
        CLxUser_CommandService service;
        if (service.m_loc) service.ExecuteArgString(LXfCMD_ALERT_NONE | LXfCMD_EXEC_LOG_WHEN_FAILED_OFF, LXiCTAG_NULL, NAME);
        waiting = nullptr;
    }
    if (!own.begun) {       // no command could be run: as it is
        work(with);
        own.back = true;
    }
    return own.back;
}
