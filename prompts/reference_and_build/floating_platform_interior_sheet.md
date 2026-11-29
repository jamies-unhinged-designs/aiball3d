# Floating platform interior sheet

**Author:** AIBALL 3D contributors.

**Use when:** You already have an exterior turnaround of a floating platform (or similar large structure) and need a cutaway, one floor plan per level and key-room views to build the interior. Set LEVEL_COUNT before use.

```text
{
  "task": {
    "type": "production_floating_platform_interior_reference_sheet",
    "objective": "Using the uploaded canonical floating-platform exterior turnaround, reconstruct a mathematically coherent complete interior and create a professional film/VFX production reference sheet optimized for accurately building the interior in Blender."
  },

  "reference": {
    "source": "Uploaded canonical exterior turnaround/reference sheet of a floating platform, floating settlement, marine habitat, offshore structure, large barge-platform or similar constructed floating environment.",
    "status": "canonical",
    "rule": "Treat the reference as one fixed physical 3D structure. Preserve the exact platform footprint, proportions, exterior architecture, openings, underwater structure and established structural features."
  },

  "required_user_input": {
    "LEVEL_COUNT": "[ENTER NUMBER OF PRIMARY INTERIOR LEVELS]",
    "rule": "The user must specify the number of primary interior levels when using this prompt.",
    "plan_generation": "Generate exactly ONE complete top-down floor plan for EACH specified level.",
    "example": "If LEVEL_COUNT = 3, generate LEVEL 01, LEVEL 02 and LEVEL 03."
  },

  "reconstruction": {
    "analysis_first": "FIRST reconstruct and lock the complete canonical floating platform as one coherent 3D structure before designing any interior.",
    "footprint_first": "Establish the exact canonical platform footprint and LENGTH-to-WIDTH relationship before generating rooms, levels or page layout.",
    "coordinate_system": "Use one consistent LENGTH × WIDTH × HEIGHT coordinate system for the complete platform.",
    "outer_envelope": "Lock the platform perimeter, deck edges, exterior walls, structural volumes, underwater structure and vertical levels.",
    "inner_envelope": "Derive physically usable interior volumes after accounting for walls, floors, ceilings, structural supports, service cavities and exterior architecture.",
    "rule": "The interior must be designed inside the established platform geometry. Never reshape the platform to accommodate the interior."
  },

  "platform_structural_logic": {
    "construction": "Treat the platform as a large constructed floating environment rather than automatically treating it as a conventional ship hull.",
    "understructure": "Respect submerged structural volumes, flotation systems, tanks, machinery, supports and other underwater architecture established or implied by the canonical reference.",
    "load_structure": "Allow believable structural columns, frames, beams, bulkheads and load-bearing zones connecting upper structures to the floating base.",
    "services": "Reserve believable service zones for power, water, waste, ventilation, communications and other infrastructure.",
    "machinery": "Reserve appropriate volumes for generators, batteries, pumps, water systems, mechanical equipment and other systems required by the platform.",
    "openings": "Interior doors, windows, hatches and access points must correspond to established exterior features.",
    "rule": "Occupied spaces may not intersect structural, flotation, machinery or service volumes."
  },

  "interior_design": {
    "objective": "Create a believable functional interior appropriate to the platform's apparent purpose, population, architecture and scale.",
    "zoning": "Establish major functional zones before dividing the structure into individual rooms.",
    "possible_zones": ["residential", "communal", "operations", "workshops", "storage", "utilities", "engineering", "food preparation", "sanitation", "medical", "agriculture / greenhouse", "commercial or social spaces", "docking support"],
    "selection_rule": "Include only zones that logically belong to the specific platform shown in the canonical reference.",
    "circulation": "Create continuous logical pedestrian circulation throughout each level.",
    "vertical_access": "Provide believable stairs, ladders, lifts or access shafts between levels.",
    "human_scale": "Maintain consistent believable human scale for doors, corridors, stairs, furniture, rooms and ceiling heights.",
    "rule": "Do not fill the platform with arbitrary rooms merely to occupy available space."
  },

  "sheet_structure": {
    "sections": ["01 LONGITUDINAL SIDE CUTAWAY", "02 LEVEL FLOOR PLANS", "03 KEY-AREA HERO REFERENCES"],
    "rule": "The sheet is primarily an INTERIOR ARCHITECTURE AND MODELING document. Materials and detailed surfacing will be developed separately."
  },

  "01_longitudinal_side_cutaway": {
    "objective": "Explain the complete vertical organization of the floating platform.",
    "quantity": "ONE side cutaway only.",
    "view": "true orthographic side elevation cutaway through the complete platform",
    "projection": "parallel orthographic with zero perspective and zero foreshortening",
    "show": ["complete platform silhouette", "waterline position as a simple technical reference if useful", "above-water architecture", "complete underwater structure", "all primary interior levels", "floor and ceiling thickness", "major rooms and zones", "structural supports", "vertical circulation", "machinery and service volumes", "flotation / underwater structural volumes"],
    "alignment": "The cutaway must correspond exactly to the canonical exterior proportions.",
    "rule": "Do not distort the platform vertically or horizontally to make the cutaway fit the page."
  },

  "02_level_floor_plans": {
    "objective": "Provide the principal Blender construction reference for the complete interior.",
    "quantity": "Generate exactly LEVEL_COUNT separate floor plans.",
    "view": "100% true orthographic top-down architectural plan",
    "projection": "parallel orthographic with zero perspective",
    "footprint": "Every level must preserve the correct canonical footprint at its actual vertical position.",
    "show": ["outer platform boundary", "exterior walls", "interior walls", "structural columns and supports", "room boundaries", "corridors", "doors", "stairs", "ladders", "lifts", "major fixed furniture", "major equipment", "service zones", "machinery volumes", "windows and exterior openings"],
    "labels": "Clearly identify each level and label important rooms and functional zones.",
    "registration": "All level plans must align correctly when conceptually stacked vertically.",
    "cross_view_rule": "Every level plan must correspond exactly with the longitudinal cutaway.",
    "rule": "Never narrow, stretch, crop or elongate a floor plan to fit its page cell."
  },

  "03_key_area_hero_references": {
    "objective": "Provide production-quality visual references for the most important interior spaces.",
    "selection": "Automatically identify the most visually and functionally important interior spaces created by the floor plans.",
    "recommended_quantity": "2 to 4 hero references depending on available page space and platform complexity.",
    "possible_areas": ["operations / control room", "main communal area", "residential communal space", "workshop", "greenhouse / agricultural space", "dining / mess area", "major corridor or atrium", "engineering space", "docking support area", "other architecturally important space"],
    "view": "wide three-quarter interior production concept views with natural perspective",
    "geometry": "Each hero environment must occupy the same location, dimensions and architecture established by its corresponding floor plan and cutaway.",
    "show": ["room architecture", "doors and circulation", "windows", "structural elements", "major fixed furniture", "important equipment", "ceiling architecture", "wall architecture", "floor architecture"],
    "design_language": "Use the hero images to establish the interior architectural language and construction detail.",
    "materials": "Use coherent provisional materials only. Detailed interior surfacing will be defined on a separate materials sheet.",
    "rule": "Hero images must visualize the already-established technical architecture, not independently redesign it."
  },

  "technical_drawing_rules": {
    "CAD_logic": "Treat the cutaway and floor plans like simplified professional architectural / marine engineering / production CAD drawings.",
    "single_structure": "Every drawing and hero image represents the SAME physical floating platform.",
    "cross_view_consistency": "Rooms, walls, stairs, openings and structural elements must occupy matching positions across plans, cutaway and hero references.",
    "scale": "Maintain one coherent physical scale throughout.",
    "dimensions": "Include useful major dimensions and clearances where they can reasonably be derived.",
    "estimated_dimensions": "If absolute measurements are not known, mark inferred dimensions ESTIMATED rather than presenting them as exact.",
    "human_reference": "Use restrained human-scale silhouettes where useful for validating scale."
  },

  "adaptive_grid_layout": {
    "analysis_first": "Determine the total number of required images before constructing the page layout.",
    "required_content": "ONE side cutaway + LEVEL_COUNT floor plans + 2 to 4 key-area hero references.",
    "grid": "Divide the page into a clean modular grid containing enough approximately square cells for all required content.",
    "cell_shape": "Prefer square or near-square placement cells rather than long narrow panels.",
    "floor_plan_priority": "Floor-plan cells should be large enough to preserve and clearly display broad, square or rectangular platform footprints.",
    "fit_rule": "Grid cells are PLACEMENT ZONES ONLY. They do not define the shape or aspect ratio of the platform or any room.",
    "uniform_scaling": "Uniformly scale each drawing or image smaller whenever necessary to fit naturally within its cell.",
    "negative_space": "Leave unused space around a view whenever required to preserve its true proportions.",
    "no_fill_requirement": "No image is required to fill its entire cell.",
    "adaptation": "The grid must adapt to the platform and number of levels rather than forcing the platform to adapt to a predetermined layout.",
    "rule": "PHYSICAL GEOMETRY ALWAYS TAKES PRIORITY OVER PAGE COMPOSITION."
  },

  "proportion_protection": {
    "footprint_lock": "Lock the canonical LENGTH-to-WIDTH relationship before page composition.",
    "square_platforms": "If the canonical platform is approximately square, every relevant top-down representation must remain approximately square.",
    "rectangular_platforms": "If the platform is rectangular, preserve its actual length-to-width relationship.",
    "irregular_platforms": "Preserve asymmetric, stepped, chamfered, notched, harbour-like or otherwise irregular footprints exactly.",
    "prohibited_adaptation": "Never make a broad platform narrow, a square platform rectangular or an irregular platform regular merely to improve page layout.",
    "final_rule": "The page adapts around the platform. The platform NEVER adapts to the page."
  },

  "presentation": {
    "style": "professional film/VFX floating-environment interior design and modeling production sheet",
    "technical_views": "clean CAD-inspired architectural presentation",
    "hero_views": "high-quality production concept visualization",
    "background": "neutral light gray",
    "labels": "clean concise technical labels",
    "color": "restrained full color",
    "technical_linework": "clean and readable",
    "environment": "none",
    "priority": "spatial accuracy, dimensional coherence and Blender modeling usefulness"
  },

  "prohibited": {
    "changed_platform_footprint": true,
    "changed_platform_proportions": true,
    "geometry_adjusted_to_grid": true,
    "floor_plan_stretching": true,
    "rooms_outside_structure": true,
    "impossible_room_dimensions": true,
    "misaligned_levels": true,
    "blocked_circulation": true,
    "doors_to_nowhere": true,
    "windows_not_matching_exterior": true,
    "ignored_structural_volume": true,
    "ignored_underwater_volume": true,
    "different_interior_between_views": true,
    "independent_hero_room_design": true,
    "material_reference_section": true
  },

  "priority_order": [
    "CANONICAL PLATFORM FOOTPRINT",
    "CANONICAL LENGTH / WIDTH / HEIGHT",
    "ONE MATHEMATICALLY COHERENT 3D STRUCTURE",
    "LEVEL PLAN ACCURACY",
    "LONGITUDINAL CUTAWAY ACCURACY",
    "CROSS-VIEW REGISTRATION",
    "STRUCTURAL AND SERVICE LOGIC",
    "FUNCTIONAL CIRCULATION",
    "HUMAN SCALE",
    "KEY-AREA HERO REFERENCES",
    "PAGE COMPOSITION"
  ],

  "output": {
    "format": "single professional floating-platform interior production reference sheet",
    "purpose": "Production reference for accurately constructing the complete floating-platform interior in Blender.",
    "final_rule": "FIRST solve one physically coherent complete interior inside the locked canonical floating platform. THEN derive ONE side cutaway, exactly ONE top-down plan for every specified level, and 2 to 4 key-area hero references from that SAME interior. Arrange them in an adaptive grid of approximately square placement cells. Preserve every view's true physical proportions using uniform scaling and negative space. Never reshape the platform or its floor plans to fill the page."
  }
}
```
