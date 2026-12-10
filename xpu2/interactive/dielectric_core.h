// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Overlapping dielectrics: MoonRay's material priority ("Simple Nested Dielectrics in Ray Traced Images"), which its
// scalar path tracer alone draws (PathIntegratorUtil updateMaterialPriorities), for both XPU2 lanes. The kit sets it
// from each object's Dielectric Priority (kit dielectrics.py).
//
// A path carries the priority media it is inside: up to four materials, each with how many times the path has
// entered it, so self-overlapping geometry of one material is passed. At a hit of a material with a priority, the
// list is updated as MoonRay updates it: a hit of lower priority (a larger number) than the medium the path is in, or
// one entered while already inside the same material or left while still inside it, is false: no surface, the ray
// going straight on. Where the path is inside a priority medium, the surface bends light by that medium's index, not
// air's (State::mediumIor, ShaderIor). The new list is a transmission child's (and a continuation's); a reflection
// child keeps its parent's.
#pragma once

namespace xpu2 { namespace interactive { namespace dielectric {

struct Entry {
    unsigned id;  // the material's (its record's offset, unique to it); 0 count: empty
    int priority;
    float ior;    // its index (Material::ior: DwaBase's refractive index, 1 for other materials)
    unsigned count;
};
struct List {
    Entry e[4];
};

X2_HD inline List empty() {
    List l;
    for (int i = 0; i < 4; ++i) l.e[i] = Entry{0u, 0, 1.0f, 0u};
    return l;
}
// getHighestPriorityMaterial: the medium the path is in (the lowest number), -1 for none (air).
X2_HD inline int highest(const List& l) {
    int found = -1;
    for (int i = 0; i < 4; ++i)
        if (l.e[i].count && (found < 0 || l.e[i].priority < l.e[found].priority)) found = i;
    return found;
}
X2_HD inline unsigned countOf(const List& l, unsigned id) {
    for (int i = 0; i < 4; ++i)
        if (l.e[i].count && l.e[i].id == id) return l.e[i].count;
    return 0u;
}
// addPriorityMaterial: one more entry of a material already in, else the first empty slot (none: as MoonRay, left out).
X2_HD inline void add(List& l, unsigned id, int priority, float ior) {
    for (int i = 0; i < 4; ++i)
        if (l.e[i].count && l.e[i].id == id) {
            ++l.e[i].count;
            return;
        }
    for (int i = 0; i < 4; ++i)
        if (!l.e[i].count) {
            l.e[i] = Entry{id, priority, ior, 1u};
            return;
        }
}
// removePriorityMaterial.
X2_HD inline void remove(List& l, unsigned id) {
    for (int i = 0; i < 4; ++i)
        if (l.e[i].count && l.e[i].id == id) {
            if (--l.e[i].count == 0u) l.e[i] = Entry{0u, 0, 1.0f, 0u};
            return;
        }
}

struct Step {
    float mediumIor;  // the index on the far side of the surface from the material's (State::mediumIor)
    bool falseHit;    // no surface here: the ray goes straight on
    List next;        // the list past the surface (a transmission child's and a continuation's)
};
// updateMaterialPriorities (the camera's medium material left out: the kit sets none).
X2_HD inline Step step(const List& now, unsigned id, int priority, float ior, bool entering) {
    Step s;
    s.next = now;
    s.falseHit = false;
    const int top = highest(now);
    s.mediumIor = top >= 0 ? now.e[top].ior : 1.0f;
    if (priority <= 0) return s;
    unsigned count;
    if (entering) {
        count = countOf(s.next, id);
        add(s.next, id, priority, ior);
    } else {
        remove(s.next, id);
        count = countOf(s.next, id);
        const int after = highest(s.next);
        s.mediumIor = after >= 0 ? s.next.e[after].ior : 1.0f;
    }
    if (top >= 0 && (priority > now.e[top].priority || count > 0u)) s.falseHit = true;
    return s;
}

}}}  // namespace xpu2::interactive::dielectric
