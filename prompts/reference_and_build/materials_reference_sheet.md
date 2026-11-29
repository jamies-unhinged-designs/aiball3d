# Materials reference sheet

**Author:** AIBALL 3D contributors.

**Use when:** The geometry is settled and you need a surfacing sheet (material zones, Principled BSDF values, texture channels, weathering, decals) to build Blender materials from. Works for any hard-surface vehicle or structure.

```text
{
  "task": {
    "type": "production_blender_material_reference_sheet",
    "objective": "Using the uploaded canonical vessel turnaround, create a professional production-style MATERIALS, SURFACING, TEXTURES, WEATHERING AND DECALS reference sheet optimized for recreating the asset in Blender."
  },

  "reference": {
    "source": "Uploaded canonical turnaround/reference sheet of a vessel, submarine, spacecraft, boat, barge, floating platform or other hard-surface vehicle.",
    "status": "canonical",
    "rule": "The uploaded turnaround defines the finished geometry and design. Do not redesign the asset. This sheet defines SURFACING only."
  },

  "sheet_structure": {
    "rule": "Organize the sheet as a professional surfacing/look-development specification rather than another vehicle turnaround.",
    "sections": ["01 MATERIAL ASSIGNMENT", "02 MASTER MATERIAL LIBRARY", "03 TEXTURE CHANNELS", "04 SURFACE SCALE & MICRODETAIL", "05 WEATHERING STACK", "06 DECALS & MARKINGS"],
    "complete_vessel_limit": "Show only ONE complete vessel image on the entire sheet.",
    "priority": "Use page space for actionable Blender material information, not repeated vessel renders."
  },

  "01_material_assignment": {
    "objective": "Show WHERE each material belongs.",
    "vessel_image": "Use ONE complete neutral-lit vessel image as a material-zone map.",
    "zones": "Clearly separate the major material assignments using restrained color coding and numbered material IDs.",
    "IDs": "Use IDs such as MAT-01, MAT-02, MAT-03 and link them directly to the Master Material Library.",
    "rule": "This is the only complete vessel render on the sheet."
  },

  "02_master_material_library": {
    "objective": "Define the actual Blender shader materials required to reproduce the asset.",
    "preview": "Show EACH principal material on an identical Blender-style 3D shader sphere.",
    "consistency": "All spheres must use identical size, camera, neutral studio lighting and environment so material response can be compared accurately.",
    "examples": "Include only materials actually required by the asset: painted metals, structural metals, machined metals, rubber, composites, plastics, glass, emissives, grilles, fabrics or other relevant surfaces.",
    "properties": ["BASE COLOR", "METALLIC", "ROUGHNESS", "IOR", "COAT where relevant", "TRANSMISSION where relevant", "EMISSION where relevant", "NORMAL / BUMP STRENGTH"],
    "values": "Provide approximate physically plausible Blender Principled BSDF values or ranges.",
    "node_notes": "Where useful, briefly indicate procedural Blender inputs such as Noise Texture, Voronoi, ColorRamp, Mapping, Bump, Normal or Mix."
  },

  "03_texture_channels": {
    "objective": "Explain HOW the principal hero materials are constructed.",
    "channels": ["BASE COLOR", "ROUGHNESS", "METALLIC", "NORMAL", "HEIGHT / DISPLACEMENT", "MASKS"],
    "presentation": "For important materials, show corresponding square texture-channel samples side-by-side.",
    "readability": "Grayscale data maps must be clearly distinguishable from color maps.",
    "rule": "Show only channels actually required by each material."
  },

  "04_surface_scale_microdetail": {
    "objective": "Define believable real-world scale for surface texture.",
    "show": ["paint surface character", "metal grain", "panel variation", "scratches", "paint chips", "surface bumps", "machining marks", "rubber texture", "glass surface detail"],
    "scale_guidance": "Where useful, indicate approximate real-world size or scale for important texture features.",
    "rule": "Microdetail must reinforce the physical size of the vessel and must not make a large asset appear miniature."
  },

  "05_weathering_stack": {
    "objective": "Define weathering as a controllable layered surfacing system.",
    "sequence": ["CLEAN BASE MATERIAL", "MICRO VARIATION", "EDGE / CONTACT WEAR", "SCRATCHES / CHIPPING", "DIRT / GRIME / OIL", "ENVIRONMENTAL OR HEAT EFFECTS", "FINAL SURFACE"],
    "mask_logic": {
      "edge_wear": "convex edges and high-contact areas",
      "grime": "recesses, seams and cavities",
      "oil": "mechanical areas with believable gravity flow",
      "heat": "engines, exhausts, thrusters and heat sources",
      "environmental": "apply only effects appropriate to the vessel and its operating environment"
    },
    "rule": "Avoid uniform procedural grunge. Weathering must follow physical cause, exposure and use."
  },

  "06_decals_markings": {
    "objective": "Create a production-ready visual library of the asset's markings.",
    "include": ["VESSEL NAME / IDENTIFICATION", "AFFILIATION SYMBOLS", "SERIAL / REGISTRATION", "WARNING LABELS", "HAZARD MARKINGS", "ACCESS LABELS", "MAINTENANCE MARKINGS", "FUNCTIONAL ICONS", "DIRECTIONAL MARKINGS", "STRIPES / GRAPHICS"],
    "IDs": "Assign simple identifiers such as DECAL-01, DECAL-02 and DECAL-03.",
    "presentation": "Show decals flat, front-facing, undistorted and isolated on clean neutral backgrounds.",
    "placement": "Indicate intended placement using compact callouts associated with the single material-zone vessel.",
    "rule": "Do not invent excessive meaningless text or decorative decals."
  },

  "color_palette": {
    "objective": "Provide the canonical production color palette.",
    "swatches": "Show clean swatches for all important painted, structural, accent, glass and emissive colors.",
    "values": "Provide HEX and RGB values where useful.",
    "rule": "Derive colors from the canonical reference rather than creating a new color scheme."
  },

  "presentation": {
    "style": "professional film/VFX hard-surface surfacing and look-development reference sheet adapted for Blender",
    "background": "neutral light gray",
    "lighting": "controlled neutral studio lighting",
    "exposure": "neutral",
    "color": "full color",
    "labels": "concise technical labels and IDs",
    "layout": "clean modular production-document layout with strong hierarchy",
    "environment": "none",
    "cinematic_effects": "none"
  },

  "prohibited": {
    "geometry_redesign": true,
    "turnaround_recreation": true,
    "multiple_complete_vessel_views": true,
    "beauty_render_collection": true,
    "random_material_assignment": true,
    "random_weathering": true,
    "uniform_grunge": true,
    "meaningless_decals": true,
    "dramatic_lighting": true
  },

  "priority_order": [
    "BLENDER SHADER RECONSTRUCTION VALUE",
    "MATERIAL ASSIGNMENT CLARITY",
    "MASTER MATERIAL LIBRARY",
    "PRINCIPLED BSDF / PBR INFORMATION",
    "TEXTURE CHANNEL INFORMATION",
    "REAL-WORLD SURFACE SCALE",
    "WEATHERING AND MASK LOGIC",
    "DECALS AND MARKINGS",
    "VISUAL PRESENTATION"
  ],

  "output": {
    "format": "single professional full-color Blender surfacing reference sheet",
    "purpose": "Companion to the canonical geometry turnaround for building Blender materials, procedural node networks, texture maps, weathering and decals.",
    "final_rule": "Treat this as a production surfacing specification, not a mood board or turnaround. Show only ONE complete vessel as the material-assignment map. Use standardized shader spheres, Blender Principled BSDF values, texture-channel breakdowns, real-world surface scale, layered weathering logic and isolated decals so the asset's complete surface treatment can be reconstructed systematically in Blender."
  }
}
```
