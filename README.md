# Eyebrow Rigger

A Maya tool that builds a complete eyebrow rig from a few selected vertices: joints, circle controllers,
group controls for each brow, skin weights, and (optionally) an ngSkinTools layer, all from one window.

## Tech Stack

| NAME                   | VERSION                  |
|------------------------|--------------------------|
| Maya                   | 2025+ (PySide6)          |
| Python                 | 3.12 (Maya's built-in)   |
| PySide                 | 6                        |
| ngSkinTools (optional) | 2                        |

ngSkinTools 2 isn't required. Without it, the eyebrow joints are still weighted directly in the skin cluster;
only the separate "Eyebrows" layer is skipped.

## Installing

1. Drag and drop **install.mel** into the Maya **viewport**.
2. An **Eyebrow Rigger** button is added to the shelf that's currently open.
3. Click it to open the window. Clicking it again replaces the open window instead of stacking a second one.

## Quick Start

1. Select the joint the eyebrows should follow (for example the head joint). This is optional.
2. **Shift+select** the vertices where the eyebrow joints should go, one per joint, across one or both brows.
3. Adjust the settings in the window (everything has a sensible default).
4. Press **Rig Eyebrows**.

For each selected vertex you get a joint and a circle controller. The controllers are grouped under one group
control per brow, the mesh is bound and weighted, and the controllers are left selected, ready to test.
**Ctrl+Z** undoes the whole rig in one step.

## The Window

The settings scroll; the four rig buttons are pinned at the bottom so they're always visible.
Most sliders update a rig that's already in the scene live, as well as the next rig you build.

### Selections

Read-only boxes that follow your selection in the viewport:

- **Parent Joint**: the joint the eyebrow joints will be parented under (red if more than one joint is selected).
- **Bind these to**: the mesh(es) the selected vertices belong to.
- **Vertices**: how many vertices are selected.

### Edit Joint and Controllers

| Setting                  | What it does |
|--------------------------|--------------|
| Joint Size               | Display radius of the eyebrow joints. |
| Controller Size          | Radius of the circle controllers. The group controls re-fit around them. |
| Controller Thickness     | Line width of the controllers and group controls. |
| Controller Color         | Click the swatch to pick a color with Maya's color wheel. |
| Joint Name               | Joints are named `<name>_L_01_jnt`, `<name>_R_01_jnt`, ... Press Enter to rename existing joints. |
| Controller Name          | Controllers are named `<name>_L_01_ctrl`, ... Press Enter to rename existing controllers. |
| Mirror Joints (across X) | Every joint also gets a copy on the other side of the face (+X is the character's left). Vertices on the center line don't get a copy. |

**Controller Rotation and Distance** (click the arrow to open the dropdown):

- **Mirror Rotation to Other Side**: when on, right-side controllers get the mirror-image rotation, and
  rotating one controller also turns its partner on the other brow.
- **All Controllers**
  - **Rotate X / Y / Z** tilt every circle.
  - **Distance** slides every circle out in front of its joint.
  - **Reset All Rotations** turns them all back to facing the front.
- **Individual Controller**: pick a controller from the list (or select one in the viewport). Then:
  - **Rotate X / Y / Z** and **Distance** change just that controller.
  - **Mirror to Other Side** copies its circle (rotation, size, distance and any hand-edited CVs) onto its partner.
  - **Reset Rotation** turns it back to facing the front.

Rotation and distance only change the circle's *shape*. The joints never move, and the controllers'
channels stay at 0, so animation always starts from a clean pose.

### Edit Skin Weight

| Setting           | What it does |
|-------------------|--------------|
| Weight Reach      | How far each joint's weight spreads across the face, measured in joint spacings (1 = as far as the next joint). Higher also means a softer fade. |
| Smooth Iterations | How many smoothing passes run over the eyebrow weights (0 = none). |

These are used when the rig is built. To change the weighting of an existing rig, adjust them and press
**Reapply Changes**.

### Edit Group Control Attributes

| Setting                         | What it does |
|---------------------------------|--------------|
| Group Name                      | Group controls are named `<name>_L_group_ctrl` / `<name>_R_group_ctrl` (or `<name>_group_ctrl` without mirroring). Press Enter to rename existing ones. |
| Group Distance                  | How far the flat group curves sit in front of the front-most controller. |
| Group Rotate X / Y / Z          | Tilt the group curves (the right side is mirrored). |
| Same Color as Controllers       | When on, the group controls use the Controller Color. |
| Color Left and Right Separately | When on, the left and right group controls each get their own color. |
| Group Color / Right Group Color | Click a swatch to pick the color. |

Each group control is a flat outline that follows the shape of its brow's controllers. Moving, rotating or
scaling it moves that whole eyebrow.

### Rig Buttons

| Button                        | What it does |
|-------------------------------|--------------|
| Rig Eyebrows                  | Builds the rig from the current selection and settings. |
| Reapply Changes               | Deletes the last rig and rebuilds it on the same joint and vertices with the current settings. One Ctrl+Z restores the old rig. |
| Reselect Previous Selection   | Selects the joint and vertices you used for the last rig again. |
| Delete Joints & Controllers   | Deletes the last rig (or every eyebrow joint and controller in the scene if the last rig is gone), after asking first. The joints are taken out of the skin before deleting, so the mesh keeps working. |

## How the Rig Is Built

1. **Joints**: one joint per selected vertex (plus mirror copies), parented under the selected joint if there is one.
2. **Controllers**: a circle per joint inside a `_grp` offset group, driving the joint with a parent constraint.
3. **Group controls**: one flat outline per brow in front of the face, with that brow's controllers parented under it.
4. **Binding**: if a parent joint is selected and the mesh isn't skinned yet, Maya's **Interactive Bind Skin**
   is run with the parent joint, so you can adjust the bind volumes afterwards.
5. **Weighting**: the eyebrow joints are added to the skin. Each joint gets an even share of the brow line,
   fading out smoothly across the face (Weight Reach), then the weights are smoothed (Smooth Iterations).
6. **ngSkinTools** (if installed): the skin is split into a **Base Weights** layer and an **Eyebrows** layer
   with a mask. If the mesh already has layers, an Eyebrows layer is added on top and the existing layers are left alone.

Every joint, controller and group control is tagged with a small extra attribute, so the tool finds them
whatever they've been renamed to.

## Project Structure

| Path                                          | Contents |
|-----------------------------------------------|----------|
| `install.mel`                                 | Drag-and-drop installer that adds the shelf button. |
| `src/mayaRiggingTools/tools/eyebrowRigger.py` | The Eyebrow Rigger: rigging functions and the window. |
| `src/mayaRiggingTools/core/mayaWidget.py`     | `QMayaWidget`, a base window parented to Maya's main window. Opening a tool again replaces the old window. |
| `src/mayaRiggingTools/core/mayaUtilities.py`  | Placeholder for shared Maya helper functions (currently only imports). |
| `assets/icons/`                               | Shelf icons (a tool without an icon gets Maya's default Python icon). |
| `vendor/mayaSDK/`                             | Third-party Maya/PySide stubs used for code completion in the editor. Not written by us. |
| `devlog/`                                     | Notes on the requests made during development. |
| `.env`                                        | Adds `src` and `vendor/mayaSDK` to `PYTHONPATH` for the editor. |

## Code Structure

`eyebrowRigger.py` is split into two parts:

- **Rigging functions** (top of the file) do the work in the Maya scene. They can also be called from the
  Script Editor without the window, for example `add_joints_to_selected_vertices()`, `delete_eyebrow_rig()`,
  `set_eyebrow_control_radius(5)`, `rename_eyebrow_controls("brow")`.
- **`EyebrowRiggerWidget`** (bottom of the file) builds the window. It reads the settings from its sliders,
  checkboxes and name boxes and passes them to the rigging functions. A Maya `scriptJob` keeps the
  Selections boxes in sync with the viewport.
