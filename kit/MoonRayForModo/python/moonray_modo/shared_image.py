# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Read only an existing immutable renderer mapping; acknowledge in every exit path."""
import ctypes,re
from ctypes import wintypes
# A picture of any size is taken whole, as the renderers hand it over (modo_shared_image.h): there is no limit to its
# bytes. It was 64 MB, so a 4K picture was not taken and the preview stayed black until the render was done. Its sides
# are those of a render (16 to 16384, rdla.py), checked below.

class Withdrawn(OSError):
 """A frame the renderer has already taken back: it waits five seconds for a frame to be read, and Modo's thread was
 busy for longer (a fast drag of a heavy scene). Newer frames follow; nothing is wrong with the render."""

_API=None

def _api():
 """Windows' calls, their arguments told once: told at every picture, they took as long as the picture's copy."""
 global _API
 if _API is None:
  api=ctypes.WinDLL('kernel32',use_last_error=True)
  api.OpenFileMappingW.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.LPCWSTR];api.OpenFileMappingW.restype=wintypes.HANDLE
  api.OpenEventW.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.LPCWSTR];api.OpenEventW.restype=wintypes.HANDLE
  api.MapViewOfFile.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.DWORD,wintypes.DWORD,ctypes.c_size_t];api.MapViewOfFile.restype=ctypes.c_void_p
  api.UnmapViewOfFile.argtypes=[ctypes.c_void_p];api.CloseHandle.argtypes=[wintypes.HANDLE];api.SetEvent.argtypes=[wintypes.HANDLE]
  _API=api
 return _API

def shown(line):
 """A drag's picture that a renderer wrote where a window of the plug-in's draws it from (live_window; "@@MODO_LIVE <generation> <key> <width>
 <height>"), as receive gives one, with nothing for its bytes: it is on the screen, or will be before this is read."""
 parts=line.split()
 if len(parts)!=5 or parts[0]!='@@MODO_LIVE':raise ValueError('Malformed live picture')
 return int(parts[1]),parts[2],int(parts[3]),int(parts[4]),None

def receive(line,pid,room=None):
 """A picture a renderer handed over: (generation, key, width, height, its bytes). room: where one that is ready to draw goes instead
 (picture_room.Room): the image that holds it is given in place of its bytes."""
 parts=line.split()
 if len(parts)!=6 or parts[0]!='@@MODO_SHARED':raise ValueError('Malformed image publication')
 _,generation,key,width,height,name=parts
 generation,width,height=int(generation),int(width),int(height)
 if not re.fullmatch(r'Local\\MoonRayForModo_'+str(int(pid))+r'_\d+',name):raise ValueError('Unexpected image mapping owner')
 api=_api()
 ack=api.OpenEventW(2,False,name+'_ack');mapping=None;view=None
 try:
  # A picture ready to draw (display8_..., MoonLightIPR's drag steps: display_table) is 8-bit RGBA; others three floats.
  size=width*height*(4 if key.startswith('display8_') else 12)
  if generation<0 or not 0<width<=16384 or not 0<height<=16384 or not re.fullmatch('[A-Za-z0-9_]{1,64}',key):raise ValueError('Invalid image dimensions or buffer key')
  if not ack:raise Withdrawn('Image acknowledgment event unavailable')
  mapping=api.OpenFileMappingW(4,False,name)
  if not mapping:raise Withdrawn('Image mapping unavailable')
  view=api.MapViewOfFile(mapping,4,0,0,size)
  if not view:raise OSError('Cannot map image pixels')
  if room is not None and key.startswith('display8_'):
   place,image=room(width,height)
   ctypes.memmove(place,view,size)
   return generation,key,width,height,image
  return generation,key,width,height,ctypes.string_at(view,size)
 finally:
  if view:api.UnmapViewOfFile(view)
  if mapping:api.CloseHandle(mapping)
  if ack:api.SetEvent(ack);api.CloseHandle(ack)
