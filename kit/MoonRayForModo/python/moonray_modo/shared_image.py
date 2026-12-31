# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Read only an existing immutable renderer mapping; acknowledge in every exit path."""
import ctypes,re,struct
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

# What comes before a picture's depths (native-port/picture_depths.h): how wide and how high they are, one over the depth of the nearest.
DEPTHS=struct.Struct('<IIfI')

def _depths(api,mapping,view,at,width,height,image,room):
 """How deep a picture lies, which stands after it; None where that is not what it should be."""
 across,down,nearest,_=DEPTHS.unpack(ctypes.string_at(view+at,DEPTHS.size))
 if not 0<across<=width or not 0<down<=height or not 0<nearest<float('inf'):return None
 count=across*down
 whole=api.MapViewOfFile(mapping,4,0,0,at+DEPTHS.size+2*count)
 if not whole:return None
 try:
  from .moved_picture import Depths
  numbers=room.depths(image,count) if room is not None else (ctypes.c_uint16*count)()
  ctypes.memmove(numbers,whole+at+DEPTHS.size,2*count)
  return Depths(across,down,nearest,numbers)
 finally:api.UnmapViewOfFile(whole)

def receive(line,pid,room=None):
 """A picture a renderer handed over: (generation, key, width, height, its bytes). room: where one that is ready to draw goes instead
 (picture_room.Room): the image that holds it is given in place of its bytes. Where how deep it lies comes with it (its key display8z_...:
 native-port/picture_depths.h), the image has that (depths) and the key is the picture's own. That of a picture at rest comes by itself
 (depths8z_...): the key is then depths, and it in place of the bytes."""
 parts=line.split()
 if len(parts)!=6 or parts[0]!='@@MODO_SHARED':raise ValueError('Malformed image publication')
 _,generation,key,width,height,name=parts
 generation,width,height=int(generation),int(width),int(height)
 if not re.fullmatch(r'Local\\MoonRayForModo_'+str(int(pid))+r'_\d+',name):raise ValueError('Unexpected image mapping owner')
 api=_api()
 ack=api.OpenEventW(2,False,name+'_ack');mapping=None;view=None
 try:
  # A picture ready to draw (display8_..., MoonLightIPR's drag steps: display_table) is 8-bit RGBA; others three floats.
  alone=key.startswith('depths8z_');deep=alone or key.startswith('display8z_')
  size=0 if alone else width*height*(4 if deep or key.startswith('display8_') else 12)
  if generation<0 or not 0<width<=16384 or not 0<height<=16384 or not re.fullmatch('[A-Za-z0-9_]{1,64}',key):raise ValueError('Invalid image dimensions or buffer key')
  if not ack:raise Withdrawn('Image acknowledgment event unavailable')
  mapping=api.OpenFileMappingW(4,False,name)
  if not mapping:raise Withdrawn('Image mapping unavailable')
  view=api.MapViewOfFile(mapping,4,0,0,size+(DEPTHS.size if deep else 0))
  if not view:raise OSError('Cannot map image pixels')
  if alone:return generation,'depths',width,height,_depths(api,mapping,view,0,width,height,None,None)
  if deep:key='display8_'+key[10:]
  if room is not None and key.startswith('display8_'):
   place,image=room(width,height)
   ctypes.memmove(place,view,size)
   if deep:image.depths=_depths(api,mapping,view,size,width,height,image,room)
   return generation,key,width,height,image
  return generation,key,width,height,ctypes.string_at(view,size)
 finally:
  if view:api.UnmapViewOfFile(view)
  if mapping:api.CloseHandle(mapping)
  if ack:api.SetEvent(ack);api.CloseHandle(ack)
