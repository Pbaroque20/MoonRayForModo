# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""moonray.light.convert: the selected Modo lights made MoonRay lights, each the Modo light itself with the MoonRay
package of its class, lighting the scene as it did (moonray_modo/light_convert.py); moonray.light.revert: the selected
MoonRay lights made plain Modo lights again. Offered on the Item List's right-click menu of a light and in the MoonRay
menu."""
import os
import sys
package_root=os.path.join(os.path.dirname(os.path.dirname(__file__)),"python")
if package_root not in sys.path: sys.path.insert(0,package_root)
import lx
import lxu.command


def register():
    class Convert(lxu.command.BasicCommand):
        """The selected Modo lights made MoonRay lights (an area light a Rect or Disk Light by its shape, a point light a
        Sphere Light, and so on), each keeping its name, place, size, parent, children and Lighting controls, with its
        colour and strength as MoonRay renders the Modo light."""
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):
            from moonray_modo.light_convert import selected_lights
            try:return bool(selected_lights())
            except Exception:return False
        def basic_Execute(self,msg,flags):
            import modo
            from moonray_modo.light_convert import convert,convertible,selected_lights
            made,said=[],[]
            for light in selected_lights():
                reason=convertible(light)
                if reason:said.append(reason);continue
                try:
                    item,failed=convert(light)
                    made.append(item)
                    if failed:said.append('%s: could not set %s'%(item.name,', '.join(failed)))
                except (ValueError,RuntimeError,LookupError) as exc:
                    said.append(str(exc))
            if made:modo.Scene().select(made)
            for words in said:lx.out('MoonRay: '+words)
            if said:
                from moonray_modo import editor_style
                try:editor_style.say('Convert to MoonRay Light','\n'.join(said),'Warning')
                except Exception:pass
            try:
                from moonray_modo import property_notifications
                property_notifications.notify()
            except Exception:pass

    lx.bless(Convert,'moonray.light.convert')

    class Revert(lxu.command.BasicCommand):
        """The selected MoonRay lights made plain Modo lights again, as Change to Modo Camera does for a camera: the
        same item, place, size and animation, its MoonRay package taken off."""
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):
            from moonray_modo.light_convert import selected_moonray_lights
            try:return bool(selected_moonray_lights())
            except Exception:return False
        def basic_Execute(self,msg,flags):
            from moonray_modo.light_convert import revert,selected_moonray_lights
            for light in selected_moonray_lights():
                try:revert(light)
                except (ValueError,RuntimeError,LookupError) as exc:lx.out('MoonRay: '+str(exc))
            try:
                from moonray_modo import property_notifications
                property_notifications.notify()
            except Exception:pass

    lx.bless(Revert,'moonray.light.revert')


# A fault here must not keep the rest of the kit from loading.
try:register()
except Exception as exc:
    try:lx.out('MoonRay light conversion is unavailable: %s'%exc)
    except Exception:pass
