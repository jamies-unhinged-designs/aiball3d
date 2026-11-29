# Character turnaround sheet

**Author:** AIBALL 3D contributors.

**Use when:** You have a character and need a clean four-view turnaround for modelling or rigging.

How to use: upload two images, a clear full-body front view (proportions, clothing, footwear) and a clear front-facing close-up of the face. For best results also give the character's height and weight, which helps keep body proportions consistent across the four views. Then paste the prompt with the images.

```text
{
  "task": {
    "type": "character_turnaround_sheet",
    "objective": "Create a clean four-view production turnaround sheet of the uploaded character for accurate character reference and 3D modelling."
  },

  "reference": {
    "source": {
      "full_body_reference": "Uploaded full-body front image of the character. Use as the authoritative reference for body proportions, physique, clothing, footwear, hairstyle silhouette and overall character design.",
      "face_reference": "Uploaded close-up image of the character's face. Use as the highest-priority authoritative reference for facial identity, facial structure, skin, hair and all visible facial details."
    },
    "status": "canonical"
  },

  "preserve": {
    "character_identity": "exact",
    "face": "exact to the uploaded close-up face reference",
    "facial_features": "exact",
    "skin_and_visible_details": "exact",
    "hair": "exact",
    "body_proportions": "exact to the uploaded full-body reference",
    "physique": "exact",
    "clothing": "exact",
    "footwear": "exact",
    "colours_and_materials": "exact",
    "visual_style": "exact",
    "character_continuity_across_views": "exact"
  },

  "modify": {
    "presentation": "Convert the canonical uploaded character into a professional four-view character turnaround sheet while making no changes to the established character design or identity."
  },

  "parameters": {
    "layout": "Four evenly spaced full-body character views arranged horizontally from left to right across one landscape canvas.",
    "view_1": "FRONT — exact straight-on 0-degree front view",
    "view_2": "RIGHT SIDE — exact 90-degree right profile",
    "view_3": "BACK — exact straight-on 180-degree rear view",
    "view_4": "LEFT SIDE — exact 90-degree left profile",
    "panel_separation": "Use four equal visual zones with no visible panel lines, borders or dividers.",
    "pose": "Neutral upright modelling pose with level shoulders, relaxed symmetrical arms at the sides, neutral hands, straight legs and naturally spaced feet.",
    "rotation_consistency": "Treat all four views as the same physical character standing in one pose and being precisely rotated in place. Maintain identical body proportions, posture, limb placement and scale throughout.",
    "camera": "Orthographic-style character reference camera with minimal to zero perspective distortion.",
    "alignment": "All four figures at identical scale, identical camera height and standing on the same invisible baseline.",
    "framing": "Complete full body visible in every view from the top of the hair to the soles of the footwear with consistent margins.",
    "background": "Clean neutral light-grey studio background.",
    "lighting": "Soft, broad, neutral and symmetrical studio reference lighting. Illuminate the character evenly so facial features, body form, clothing and materials are clearly readable without strong directional shadowing.",
    "expression": "Match the neutral character identity of the canonical face reference.",
    "reference_priority": "The close-up face reference has highest authority for facial identity and facial details. The full-body reference has highest authority for body proportions, physique, clothing, footwear and overall silhouette."
  },

  "output": {
    "format": "single four-view character turnaround reference sheet",
    "size": "16:9 landscape",
    "quality": "high-resolution, clean, precise, production-ready character reference suitable for 3D modelling"
  },

  "validate": {
    "task_completed": true,
    "canonical_continuity": true,
    "face_matches_closeup_reference": true,
    "body_matches_full_body_reference": true,
    "four_views_correct": true,
    "consistent_scale_and_proportions": true,
    "unrequested_changes": false
  }
}
```
