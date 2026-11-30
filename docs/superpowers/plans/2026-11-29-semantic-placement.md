# Semantic Placement Implementation Plan

**Goal:** Furnish a local reading space by naming objects and placement relationships, with the engine checking its actual geometry.

**Architecture:** Compile bounded furniture recipes using the existing component compiler. Find integer poses against real half-cell contact surfaces inside the leaf package. Preview and replay the chosen poses against the same frozen source and lease, then use the existing patch, merge and visual review pipeline.

**Tech Stack:** Python engine, machine catalogue and MCP, existing SNBT renderer.

**Scope:** Place on a surface or previous object, against a wall, and at a previous object's use side. The signed receipt must distinguish supported geometry from unknown shapes. Render a synthetic reading corner and compare equivalent operations and protocol traffic.

- [x] Add the bounded pose search and diagnostics in `nbt_composition/semantic_placement.py`. Test obstructed positions, partial support, orientation, unauthorized faces and unknown shapes.
- [x] Add `authoring.try_place` and semantic `authoring.submit` in the existing leaf protocol. Validate the same lease, source, pages and fingerprint on submission. Test drift, component coverage, role isolation and unchanged legacy submission.
- [x] Exercise a complete reading corner with all three representations. Verify the final model and static routes, render the placement, and report transport measurements separately from model token costs.
