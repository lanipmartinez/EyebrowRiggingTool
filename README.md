# Maya Rigging Tools

<center>This is the rigging tools to help speed up rigging in Maya.</center>

## Tech Stack 
|NAME   |VERSION|
|-------|-------|
|python |3.12   |
|pySide |6      |


## Project Structure

1. **src:** The src folder maintains the raw code that is separate from any third-party sources used.
2. **src/mayaRiggingTools/tools:** Any tools will directly affect what happens in our Maya when using the Limb Rigger.
3. **src/mayaRiggingTools/core:** 
4. **.env:** Our environment in this case would be the Maya software, where our Limb Rigger is applicable.
5. **vendor:** This includes any third-party sources we used for our Limb Rigger that is *not* created by us.
6. **assets:** Assets includes mainly images (the thumbnail) used for our Limb Rigger.

# Limb Rigger
### How to **Install**:
- Drag and drop the <u>**install.mel**</u> into the **viewport** of your Maya.
### How to use the plugin:
1. Click the Limb Rigger in your shelf to open once installed into Maya.
2. Select your **root** joint, then **middle** joint, and finally **end** joint. 
3. Name your limb appropriately (EX: arm_l_ )
4. Press the button to activate the rigger next to the textbox.

# Hand Rigger
### How to use the plugin:
1. Click the Hand Rigger in your shelf (it's added by the same **install.mel**).
2. Select the **wrist** joint and press **<<<**. The fingers found under the wrist are listed.
3. Name your hand appropriately (EX: hand_l_).
4. Pick the bend and spread axis that match your finger joint orientation, then press **Rig Hand**.
5. Use the global control (the plus above the wrist) for each finger's bend, curl, spread, and the predefined poses (Fist, Victory, Point, Relaxed).

---
## Code Structure

1. **The Limb Rigger widget class** provids the window and UI. Our **LimbRigger class** is what provides the main functionality (Selecting joints, getting the parent, and providing exceptions.)
2. The class that the Limb Rigger is dependent on is the Limb Rigger class.


