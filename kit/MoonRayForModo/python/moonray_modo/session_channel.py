# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""One acknowledged command at a time in an event-backed Windows mapping."""
import ctypes,mmap,os,struct,uuid
from ctypes import wintypes

class Channel:
 def __init__(self):
  self.name='Local\\MoonRayForModoCommand_%d_%s'%(os.getpid(),uuid.uuid4().hex)
  self.memory=mmap.mmap(-1,65536,tagname=self.name,access=mmap.ACCESS_WRITE)
  self.api=ctypes.WinDLL('kernel32',use_last_error=True)
  self.api.CreateEventW.argtypes=[ctypes.c_void_p,wintypes.BOOL,wintypes.BOOL,wintypes.LPCWSTR];self.api.CreateEventW.restype=wintypes.HANDLE
  self.api.SetEvent.argtypes=[wintypes.HANDLE];self.api.SetEvent.restype=wintypes.BOOL
  self.api.CloseHandle.argtypes=[wintypes.HANDLE]
  self.api.GetTickCount64.argtypes=[];self.api.GetTickCount64.restype=ctypes.c_uint64
  self.event=self.api.CreateEventW(None,True,False,self.name+'_ready')
  if not self.event:self.memory.close();raise OSError('Cannot create scene command event')
 def send(self,text):
  payload=text.encode('utf-8')
  if not 0<len(payload)<=self.HELD-4:raise ValueError('Scene command is too large')
  self.memory.seek(4);self.memory.write(payload)
  self.memory.seek(0);self.memory.write(struct.pack('<I',len(payload)))
  if not self.api.SetEvent(self.event):raise OSError('Cannot publish scene command')
 # The mapping's last eight bytes, which no command reaches: until when, by Windows' own clock, the session is held.
 HELD=65528
 def hold(self,on,seconds=2.5):
  """The session asked to begin no new work on its frame at rest, for seconds at most, or (off) to go on: an edit is being
  read in Modo, which puts that picture out of date, and needs the processor (modo_scene_memory.h, ModoSceneCommand.held;
  a session that does not know of it renders on)."""
  until=self.api.GetTickCount64()+int(1000*seconds) if on else 0
  self.memory[self.HELD:self.HELD+8]=struct.pack('<Q',until)
 def close(self):
  if self.event:self.api.CloseHandle(self.event);self.event=None
  self.memory.close()
