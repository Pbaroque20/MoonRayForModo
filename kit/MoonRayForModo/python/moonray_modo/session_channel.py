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
  self.api.OpenMutexW.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.LPCWSTR];self.api.OpenMutexW.restype=wintypes.HANDLE
  self.api.ReleaseMutex.argtypes=[wintypes.HANDLE]
  self.api.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];self.api.WaitForSingleObject.restype=wintypes.DWORD
  self.lock=None
  self.event=self.api.CreateEventW(None,True,False,self.name+'_ready')
  if not self.event:self.memory.close();raise OSError('Cannot create scene command event')
  # The mouse gone down in Modo (press): taken back by the session as it hears of it.
  self.pressed=self.api.CreateEventW(None,False,False,self.name+'_press')
  # And where something may be pulled by it; a Render Boolean, or what one cuts, apart.
  self.pulls,self.cuts=(self.api.CreateEventW(None,False,False,self.name+of) for of in ('_pull','_cut'));self.api.ResetEvent.argtypes=[wintypes.HANDLE]
 def send(self,text):
  payload=text.encode('utf-8')
  if not 0<len(payload)<=self.HELD-4:raise ValueError('Scene command is too large')
  self.memory.seek(4);self.memory.write(payload)
  self.memory.seek(0);self.memory.write(struct.pack('<I',len(payload)))
  if not self.api.SetEvent(self.event):raise OSError('Cannot publish scene command')
 def replace(self,text):
  """A newer command in the place of the last one, where the session has not taken that yet; False where it has, or where it is
  a session that knows of no such thing (it makes the lock: modo_scene_memory.h, ModoSceneCommand)."""
  payload=text.encode('utf-8')
  if not 0<len(payload)<=self.HELD-4:return False
  if not self.lock:self.lock=self.api.OpenMutexW(0x00100001,False,self.name+'_lock')  # SYNCHRONIZE, MUTEX_MODIFY_STATE
  if not self.lock or self.api.WaitForSingleObject(self.lock,5) not in (0,0x80):return False  # (0x80: left by a session that ended)
  try:
   if self.api.WaitForSingleObject(self.event,0)!=0:return False
   self.memory.seek(4);self.memory.write(payload)
   self.memory.seek(0);self.memory.write(struct.pack('<I',len(payload)))
   return True
  finally:self.api.ReleaseMutex(self.lock)
 # The mapping's last eight bytes, which no command reaches: until when, by Windows' own clock, the session is held.
 HELD=65528
 def hold(self,on,seconds=2.5):
  """The session asked to begin no new work on its frame at rest, for seconds at most, or (off) to go on: an edit is being
  read in Modo, which puts that picture out of date, and needs the processor (modo_scene_memory.h, ModoSceneCommand.held;
  a session that does not know of it renders on)."""
  until=self.api.GetTickCount64()+int(1000*seconds) if on else 0
  self.memory[self.HELD:self.HELD+8]=struct.pack('<Q',until)
 def press(self,pull=None):
  """The session told that the mouse went down in Modo, and again while it is down: a drag may be about to begin, and after a few
  seconds with nothing to do a graphics card takes a quarter of a second to come up from its idle clocks, which the drag's first
  picture waited for (modo_scene_memory.h, ModoSceneCommand.waitOrPress; a session that knows of no such thing sleeps on).
  pull, as it goes down: whether something in the scene may be pulled by it ('cut': a Render Boolean, or what one cuts), or the view is turned
  (xpu2_session.cc, stillAhead and cutsAhead: what the pull's first picture needs beside its own is drawn while the hand is on its way)."""
  if pull is not None:
   for event,on in ((self.cuts,pull=='cut'),(self.pulls,pull and pull!='cut')):
    if event:(self.api.SetEvent if on else self.api.ResetEvent)(event)
  if self.pressed:self.api.SetEvent(self.pressed)
 def close(self):
  if self.pressed:self.api.CloseHandle(self.pressed);self.pressed=None
  for event in (self.pulls,self.cuts):
   if event:self.api.CloseHandle(event)
  self.pulls=self.cuts=None
  if self.lock:self.api.CloseHandle(self.lock);self.lock=None
  if self.event:self.api.CloseHandle(self.event);self.event=None
  self.memory.close()
