# Floating platform reference sheet

**Author:** AIBALL 3D contributors.

**Use when:** You have a hero image of a floating platform (above water) and a side/underwater reference, and need one turnaround sheet showing the whole structure above and below the waterline. Works for offshore structures, floating habitats and large barges.

```text
{
  "task": {
    "type": "color_floating_platform_reference_sheet",
    "objective": "Reconstruct the exact floating platform from the uploaded canonical reference images and create one internally consistent full-color turnaround reference sheet showing the COMPLETE structure above and below the waterline for accurate 3D modelling and material creation."
  },

  "reference": {
    "source": "Upload TWO complementary canonical references of the SAME floating platform: (1) the original HERO REFERENCE IMAGE showing the established above-water platform and settlement, and (2) the SIDE + UNDERWATER SUBSTRUCTURE REFERENCE showing the developed waterline profile, submerged architecture and underside.",
    "status": "canonical",
    "single_object_rule": "The two uploaded references depict ONE physical floating platform. They are complementary design references, not alternative versions.",
    "reference_hierarchy": {
      "hero_reference": "PRIMARY authority for the above-water platform footprint, architecture, buildings, decks, vegetation, equipment, colors, materials, weathering and overall visual identity.",
      "substructure_reference": "PRIMARY authority for waterline position, submerged depth, underwater silhouette, submerged hull volumes, observation areas, viewports, structural framing, piping, service systems and underside geometry.",
      "combination_rule": "Combine the information from both references into one coherent 3D reconstruction. Do not choose one reference instead of the other."
    },
    "conflict_rule": "If minor visual discrepancies exist because the underwater reference was developed from the hero image, preserve the original HERO reference above the waterline and preserve the SUBSTRUCTURE reference below the waterline. Resolve the transition at the waterline conservatively without redesigning either established region."
  },

  "platform_geometry": {
    "analysis_first": "FIRST reconstruct ONE complete physical floating platform in 3D mentally before composing the reference sheet. Lock the complete structure from its highest point to its lowest underwater point.",
    "footprint": "Preserve the canonical platform footprint established by the references. Preserve whether it is square, rectangular, elongated, asymmetric, stepped, chamfered, notched or contains jetties, cut-ins or projecting structures.",
    "proportions": "Lock the canonical LENGTH-to-WIDTH-to-TOTAL-HEIGHT relationship.",
    "deck_edge": "Preserve the outer perimeter and major deck-edge geometry as primary structural information.",
    "superstructure": "Reconstruct buildings, terraces, towers, cranes, vegetation, solar equipment, machinery, jetties and other visible structures according to their canonical positions and relative scale.",
    "cross_view_rule": "Every generated view must depict the exact same reconstructed platform."
  },

  "submerged_structure": {
    "status": "CANONICAL DESIGNED GEOMETRY — NOT A GENERIC INFERRED UNDERSIDE.",
    "primary_source": "Use the uploaded SIDE + UNDERWATER SUBSTRUCTURE reference as the principal authority for everything below the established waterline.",
    "preservation": "Preserve the developed submerged silhouette, vertical depth, stepped volumes, recesses, projections, observation architecture, structural framework and major mechanical systems.",
    "silhouette": "The submerged silhouette must retain the interesting vertical rhythm established by the underwater reference and visually balance the complexity of the settlement above.",
    "depth": "Preserve the substantial canonical depth beneath the waterline. Do not compress the underwater structure into a shallow barge hull.",
    "observation_area": "Preserve the below-sea-level observation lounge/gallery and its major pressure-rated viewports.",
    "viewports": "Preserve the location, scale and design language of major underwater windows and observation glazing.",
    "industrial_structure": "Preserve the heavy marine framing, structural ribs, braces, beams, maintenance structures and reinforced submerged volumes.",
    "piping": "Preserve the established industrial piping language, including major pipe runs, junctions, valves, flanges and protected service systems.",
    "underside": "Reconstruct and display the COMPLETE underside down to the lowest structural point.",
    "hidden_geometry": "Where a portion of the underside is still genuinely unseen in either reference, infer ONLY that missing portion conservatively from the established submerged design language and structural logic.",
    "continuity": "The above-water and below-water structures must join naturally at the canonical waterline and read as one engineered floating habitat.",
    "critical_rule": "DO NOT replace the designed underwater structure with a plain rectangular hull, generic barge bottom or conventional ship hull."
  },

  "whole_object_rule": {
    "complete_structure": "Treat the platform as one complete object extending continuously from the highest architectural element to the lowest underwater structural element.",
    "water_removed": "For the turnaround sheet, remove the ocean completely so the entire above-water and normally submerged structure is simultaneously visible.",
    "waterline_memory": "Although no water is shown, preserve the canonical waterline relationship internally so the correct proportion of the structure remains above and below the normal sea level.",
    "no_floating_parts": "All structural, architectural and mechanical components must appear physically connected and supported."
  },

  "appearance": {
    "color": "Preserve the canonical colors established by the uploaded references.",
    "materials": "Preserve visible painted marine steel, exposed steel, glass, wood, vegetation, solar panels, rubber, piping, rust, corrosion, weathering and other established material distinctions.",
    "above_water_authority": "Use the original hero image as the primary color and surfacing authority above the waterline.",
    "below_water_authority": "Use the underwater reference as the primary surfacing and weathering authority below the waterline.",
    "waterline_weathering": "Preserve the visual transition associated with the normal waterline, including staining, corrosion, algae or marine-growth indications where established.",
    "submerged_weathering": "Preserve the darker wet-metal character, corrosion, marine growth and industrial wear established on the underwater structure.",
    "consistency": "Colors, materials, weathering and structural details must remain consistent across every generated view."
  },

  "views": {
    "FRONT": "100% true orthographic front elevation showing the COMPLETE structure from highest point to lowest underwater point.",
    "RIGHT_SIDE": "100% true orthographic right-side elevation showing the COMPLETE above-water and underwater profile.",
    "BACK": "100% true orthographic rear elevation showing the COMPLETE structure.",
    "LEFT_SIDE": "100% true orthographic left-side elevation showing the COMPLETE above-water and underwater profile.",
    "THREE_QUARTER_FRONT": "clear front three-quarter technical reference view showing both the upper settlement and the complete submerged structure.",
    "THREE_QUARTER_BACK": "clear rear three-quarter technical reference view showing both the upper settlement and the complete submerged structure.",
    "TOP": "100% true orthographic plan view showing the complete canonical platform footprint."
  },

  "layout": {
    "page": "three horizontal rows",
    "row_1": { "structure": "two equal-width blocks", "left_50_percent": "FRONT", "right_50_percent": "RIGHT SIDE" },
    "row_2": { "structure": "two equal-width blocks matching row 1", "left_50_percent": "BACK", "right_50_percent": "LEFT SIDE" },
    "row_3": { "structure": "three equal-width blocks", "left_33_percent": "THREE-QUARTER FRONT", "center_33_percent": "THREE-QUARTER BACK", "right_33_percent": "TOP" },
    "fit_rule": "The blocks are placement zones only. Never stretch, compress, crop or reshape the platform to fill a block.",
    "vertical_fit_rule": "Because the complete underwater structure substantially increases total object height, SCALE THE COMPLETE VIEW DOWN UNIFORMLY whenever necessary rather than shortening or hiding the submerged portion.",
    "scale_rule": "Scale each complete view uniformly so the entire object fits naturally inside its assigned block.",
    "negative_space": "Leave generous empty space around every view. Filling the available block is not a goal.",
    "geometry_priority": "Canonical platform proportions and complete underwater depth always take priority over page composition."
  },

  "orthographic": {
    "FRONT_RIGHT_BACK_LEFT_TOP": "true parallel orthographic projection only",
    "perspective": "zero in orthographic views",
    "foreshortening": "zero in orthographic views",
    "camera_alignment": "exact",
    "cross_view_dimensions": "consistent",
    "side_rule": "The RIGHT and LEFT side views must clearly preserve the developed above-water-to-underwater vertical profile from the canonical substructure reference.",
    "front_back_rule": "FRONT and BACK must preserve the same canonical submerged depth established by the side reference.",
    "top_rule": "The TOP view must preserve the exact canonical platform footprint and length-to-width relationship."
  },

  "cross_view_consistency": {
    "single_reconstruction": "Generate one coherent 3D interpretation first and derive ALL seven views from that same object.",
    "upper_structure": "Buildings, decks, vegetation, cranes, jetties, solar panels and equipment must occupy identical physical locations in every view.",
    "underwater_structure": "Observation rooms, viewports, stepped submerged volumes, structural frames, piping, service systems and lowest structural points must occupy identical physical locations in every view.",
    "waterline_relationship": "Maintain the same canonical above-water versus below-water depth relationship in FRONT, RIGHT SIDE, BACK, LEFT SIDE and three-quarter views.",
    "no_regeneration": "Do not independently redesign or regenerate the underside for each view."
  },

  "presentation": {
    "style": "professional full-color film/VFX hard-surface 3D modelling reference sheet",
    "background": "uniform neutral light gray",
    "lighting": "soft neutral studio lighting illuminating both upper and lower structures clearly",
    "exposure": "even and neutral",
    "shadows": "soft and minimal",
    "color": "full canonical color",
    "environment": "none",
    "water": "none",
    "atmosphere": "none",
    "underwater_effects": "none — do not tint the submerged structure blue or simulate underwater visibility because the complete platform is presented removed from the ocean",
    "labels": "small clean labels identifying each view"
  },

  "prohibited": {
    "changed_footprint": true,
    "changed_proportions": true,
    "changed_above_water_architecture": true,
    "generic_boat_hull": true,
    "generic_barge_bottom": true,
    "flat_featureless_underside": true,
    "compressed_underwater_depth": true,
    "removed_observation_area": true,
    "simplified_submerged_structure": true,
    "different_underwater_design_between_views": true,
    "geometry_adjusted_to_page": true,
    "different_design_between_views": true,
    "invented_color_scheme": true,
    "perspective_in_orthographic_views": true,
    "water_or_ocean": true,
    "underwater_blue_tint": true,
    "cinematic_environment": true
  },

  "priority_order": [
    "ONE COHERENT COMPLETE 3D FLOATING PLATFORM",
    "CANONICAL HERO-IMAGE ABOVE-WATER DESIGN",
    "CANONICAL SIDE/UNDERWATER SUBSTRUCTURE DESIGN",
    "CANONICAL PLATFORM FOOTPRINT AND PROPORTIONS",
    "COMPLETE SUBMERGED DEPTH AND UNDERSIDE SILHOUETTE",
    "OBSERVATION ARCHITECTURE AND INDUSTRIAL UNDERWATER DETAIL",
    "SUPERSTRUCTURE POSITION AND SCALE",
    "CROSS-VIEW CONSISTENCY",
    "CANONICAL COLORS, MATERIALS AND WEATHERING",
    "TRUE ORTHOGRAPHIC ACCURACY",
    "PAGE COMPOSITION"
  ],

  "output": {
    "format": "single full-color complete floating-platform modelling turnaround reference sheet",
    "purpose": "Accurate Blender geometry modelling, material creation and texturing reference",
    "final_rule": "FIRST combine the uploaded HERO reference and SIDE + UNDERWATER SUBSTRUCTURE reference into ONE complete physical floating platform. Lock that reconstruction. THEN derive every turnaround view from that same structure. Preserve the hero design above the waterline and the developed substructure below it. Never simplify, flatten, shorten or replace the underwater structure merely to make the page easier to compose."
  }
}
```
