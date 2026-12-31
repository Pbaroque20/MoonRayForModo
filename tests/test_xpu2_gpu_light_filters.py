# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 runs light filters on the graphics card (2026-12-06). Any light filter used to send the whole scene to the CPU
lane alone ("the GPU leaves light filters to the CPU"), and a Modo photometric light renders through a cookie, so every
scene with an IES light rendered on the CPU alone, slower than CPU MoonRay (the lights soak's frame 3: 656 s and more).
The filters are uploaded with their tables, a cookie's texture on the device as a light's, and read by the GPU backend
as the CPU lane reads them; a cookie through a map shader (version 1) and a VDB filter stay on the CPU lane."""
import re
import unittest
from pathlib import Path

XPU2 = Path(__file__).resolve().parents[1] / 'xpu2/interactive'


def text(name):
    return (XPU2 / name).read_text(encoding='utf-8')


class GpuLightFilters(unittest.TestCase):
    def test_the_gpu_no_longer_refuses_every_light_filter(self):
        gpu = text('async_gpu.h')
        cpu_only = gpu[gpu.index('static std::string cpuOnly('):]
        cpu_only = cpu_only[:cpu_only.index('\n    }\n')]
        self.assertNotIn('if (!plan->filterLists.empty()) return "light filters";', cpu_only)
        self.assertIn('lights::FilterCookie) return', cpu_only)
        self.assertIn('lights::FilterVdb) return', cpu_only)

    def test_the_filters_and_their_tables_reach_the_card(self):
        gpu = text('async_gpu.h')
        for field in ('filters', 'filterLists', 'filterTables', 'meshFilterTable'):
            self.assertIn('scene_.%s = upload(' % field, gpu)
            self.assertIn('p.%s = scene_.%s' % (field, field), gpu)
        self.assertIn('p.meshFilterCount', gpu)
        # A cookie's texture is the device's copy, not the host's pointer.
        self.assertIn('f.image = pictureOnCard(data);', gpu)
        made = gpu[gpu.index('const auto pictureOnCard = '):][:2200]
        self.assertIn('at.image = reinterpret_cast<const lights::Image*>(keep(&view, sizeof(view)));', made)
        abi = text('async_gpu_abi.h')
        for field in ('const lights::Filter* filters;', 'const lights::FilterList* filterLists;', 'const U32* filterTables;',
                      'const U32* meshFilterTable;', 'U32 meshFilterCount'):
            self.assertIn(field, abi)

    def test_the_gpu_backend_reads_them_as_the_cpu_lane(self):
        device = text('async_gpu_device.h')
        self.assertIn('const lights::Filter* filters() const { return params.filters; }', device)
        body = device[device.index('const lights::FilterList* filterList(U32 geom, U32 light) const {'):]
        body = body[:body.index('\n    }\n')]
        for step in ('params.meshFilterTable[geom]', 'params.filterTables[table + light]', '&params.filterLists[list]'):
            self.assertIn(step, body)
        cpu = text('async_cpu.h')
        self.assertIn('plan.filterTables[table + light]', cpu)

    def test_routing_puts_light_filters_on_both_devices(self):
        classes = text('entity_classes.h')
        families = classes[classes.index('constexpr uint64_t GpuFamilies'):]
        families = families[:families.index(';')]
        self.assertIn('FamilyLightFilters', families)
        self.assertTrue(re.search(r'"CookieLightFilter" \|\| cls == "VdbLightFilter"\) return Class\{Support::Cpu', classes))


if __name__ == '__main__':
    unittest.main()
