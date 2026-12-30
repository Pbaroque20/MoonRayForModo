// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <algorithm>
#include <string>
#include <cstdint>
#include <cstring>
#include <stdexcept>
inline bool modoSceneMemory(const std::string& ref){return ref.rfind("modo-memory:",0)==0;}
inline std::string modoReadSceneMemory(const std::string& ref){
 const auto split=ref.find(':',12);
 if(!modoSceneMemory(ref) || split==std::string::npos)throw std::runtime_error("Invalid shared scene reference");
 const std::string count=ref.substr(12,split-12),name=ref.substr(split+1);
 if(count.empty() || count.find_first_not_of("0123456789")!=std::string::npos || name.rfind("Local\\MoonRayForModoScene_",0)!=0 || name.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_\\")!=std::string::npos)throw std::runtime_error("Invalid shared scene name");
 const auto size=std::stoull(count);
 if(!size || size>256ull*1024*1024)throw std::runtime_error("Shared scene exceeds limit");
 HANDLE mapping=OpenFileMappingA(FILE_MAP_READ,FALSE,name.c_str());
 if(!mapping)throw std::runtime_error("Shared scene unavailable");
 void* data=MapViewOfFile(mapping,FILE_MAP_READ,0,0,size);
 if(!data){CloseHandle(mapping);throw std::runtime_error("Cannot map shared scene");}
 try{std::string result(static_cast<const char*>(data),size);UnmapViewOfFile(data);CloseHandle(mapping);return result;}
 catch(...){UnmapViewOfFile(data);CloseHandle(mapping);throw;}
}

// Whether a command's beginning (its number, then its kind, a line each) is that of a change to the scene there is: not a scene
// to be loaded whole, nor the end.
inline bool modoCommandChanges(const std::string& head){
 const auto line=head.find('\n');
 return line!=std::string::npos && head.compare(line+1,6,"delta\n")==0;
}

class ModoSceneCommand {
 HANDLE mapping=nullptr,event=nullptr,lock=nullptr,press=nullptr;const char* data=nullptr;
 public:
 explicit ModoSceneCommand(const char* name){
  if(!name)return;
  std::string value(name);
  if(value.rfind("Local\\MoonRayForModoCommand_",0)!=0)throw std::runtime_error("Invalid command mapping name");
  mapping=OpenFileMappingA(FILE_MAP_READ,FALSE,name);
  if(mapping)data=static_cast<const char*>(MapViewOfFile(mapping,FILE_MAP_READ,0,0,65536));
  event=OpenEventA(SYNCHRONIZE|EVENT_MODIFY_STATE,FALSE,(value+"_ready").c_str());
  if(!data || !event){if(data)UnmapViewOfFile(data);if(mapping)CloseHandle(mapping);if(event)CloseHandle(event);throw std::runtime_error("Cannot open scene command channel");}
  // Its being there tells the kit that a command not taken yet may be written over by a newer one (session_channel.replace),
  // under it: a drag's step then goes on from where the mouse is, not from where it was when the last step was begun.
  lock=CreateMutexA(nullptr,FALSE,(value+"_lock").c_str());
  press=OpenEventA(SYNCHRONIZE,FALSE,(value+"_press").c_str());  // (none of an older kit's)
 }
 ~ModoSceneCommand(){if(data)UnmapViewOfFile(data);if(mapping)CloseHandle(mapping);if(event)CloseHandle(event);if(lock)CloseHandle(lock);if(press)CloseHandle(press);}
 bool enabled() const{return event!=nullptr;}
 bool ready() const{return event && WaitForSingleObject(event,0)==WAIT_OBJECT_0;}
 // Until a command is there, milliseconds at most; whether one is.
 bool wait(unsigned milliseconds) const{return event && WaitForSingleObject(event,milliseconds)==WAIT_OBJECT_0;}
 // Until a command is there, or the mouse goes down in Modo (session_channel.Channel.press, told again while it is down),
 // milliseconds at most: 1 a command, 2 the mouse, 0 neither. A drag may be about to begin: the graphics card is brought up from its
 // idle clocks for it (xpu2_session.cc).
 int waitOrPress(unsigned milliseconds) const{
  if(!event)return 0;
  const HANDLE both[2]={event,press};
  const DWORD got=WaitForMultipleObjects(press?2:1,both,FALSE,milliseconds);
  return got==WAIT_OBJECT_0?1:got==WAIT_OBJECT_0+1?2:0;
 }
 // Whether the kit asks for the work on the frame at rest to wait: it reads an edit, which puts the picture out of date
 // (session_channel.Channel.hold). Until a time by Windows' own clock, in the mapping's last eight bytes, which no command
 // reaches; a kit that never writes it never holds.
 bool held() const{uint64_t until=0;if(data)memcpy(&until,data+65528,sizeof until);return until && GetTickCount64()<until;}
 // Whether the command there, not taken yet, only changes the scene there is (its second line, "delta"): read, and left where
 // it is. One being written over this moment (session_channel.replace) is a drag's newer step, a change too.
 bool change() const{
  if(!ready())return false;
  if(lock && WaitForSingleObject(lock,0)==WAIT_TIMEOUT)return true;
  uint32_t size=0;memcpy(&size,data,4);
  const bool found=size<=65524 && modoCommandChanges(std::string(data+4,std::min<uint32_t>(size,64)));
  if(lock)ReleaseMutex(lock);
  return found;
 }
 // Whether the command there, not taken yet, is a step of a drag (its last line, "drag"): read, and left where it is. One
 // being written over this moment (session_channel.replace) is a drag's newer step.
 bool step() const{
  if(!ready())return false;
  if(lock && WaitForSingleObject(lock,0)==WAIT_TIMEOUT)return true;
  uint32_t size=0;memcpy(&size,data,4);
  const bool drag=size>=5 && size<=65524 && !memcmp(data+4+size-5,"drag\n",5);
  if(lock)ReleaseMutex(lock);
  return drag;
 }
 std::string receive(){
  if(!ready())throw std::runtime_error("Scene command not ready");
  struct Held{HANDLE lock;explicit Held(HANDLE h):lock(h){if(lock && WaitForSingleObject(lock,1000)==WAIT_TIMEOUT)lock=nullptr;}
   ~Held(){if(lock)ReleaseMutex(lock);}} held(lock);
  uint32_t size;memcpy(&size,data,4);
  if(!size || size>65524)throw std::runtime_error("Invalid scene command size");
  std::string text(data+4,size);ResetEvent(event);return text;
 }
};
