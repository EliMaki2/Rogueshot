# Game guide

Nearby experience orbs merge into a single orb containing their combined EXP.
Orbs last 60 seconds, flashing during their final 7.5 seconds before vanishing.
Merging resets their lifetime.

## Pause menu and ability keys

Use the movement keys (WASD by default) to move the highlighted selection and
press Select (Enter by default) to activate it. Select can be rebound in
Settings. Upgrade and starting-weapon cards also retain their number-key and
mouse shortcuts. On the death screen, Select restarts the game.

Press Esc to pause or resume by default, including during an upgrade choice.
In the pause menu, move left or right between tabs and press Select to open one;
move down into its contents and up to return to the tabs. In Stats, select an
item, then move right into its details to scroll with up and down; move left
to return to the list. Lists scroll automatically as the selection moves.
The bottom tabs are:

- **Stats:** Browse equipped weapons and abilities and the current enemy spawn
  pool. Click an item to see its stats; scroll the list or details with the
  mouse wheel. Weapon stats reflect current player stats; enemy stats are base
  multipliers before scaling.
- **Settings:** Select or click any control and press its new key; press the
  current Select key or right-click to cancel. Assigning a key already in use
  swaps the bindings. To swap another action with Select, rebind Select to that
  action's key. All three ability
  slots can use any key. Scroll to see all controls. The FPS display shortcut
  defaults to Shift+Tab+Enter; rebinding it makes it a single-key shortcut.
  Select the target framerate to enter a value from 30 to 360. Use up/down to
  adjust by one, left/right by ten, or type a value; press Select or Enter to
  apply it (or Esc to cancel). Keys assigned to movement or Select retain
  those functions while editing, even if they are digits. Simulation remains
  at 60 updates per second regardless of the rendering target.
- **Run:** Resume, restart, or quit the game. Restart and quit require
  confirmation.

Settings last until the game is closed and are kept when restarting a run.

## Weapon projectile sequences

In `weapons.json`, each entry in a weapon's `projectiles` list fires a group of
projectiles. Add an optional `delay_frames` (a non-negative integer) to wait
that many game frames after the previous group before firing it. The first
group's delay is measured from the trigger. Omitted or zero delays fire at the
same time as the preceding group; existing weapons therefore work unchanged.
The game runs at 60 frames per second.

For example:

```json
"projectiles": [
  {"type": "bullet", "count": 1, "spread_degrees": 0, "movement": "straight"},
  {"type": "pellet", "count": 3, "spread_degrees": 8, "movement": "straight", "delay_frames": 4},
  {"type": "seeker", "count": 1, "spread_degrees": 0, "movement": "homing", "turn_rate_degrees": 5, "seek_range": 300, "delay_frames": 4}
]
```

This fires immediately, then after 4 frames, then after another 4 frames. Each
group uses the original aim direction and the player's position and stats at
the time it fires. Releasing aim does not cancel a sequence; cooldown starts
when the shot is triggered, so sequences can overlap.

# Ability icons

Each ability in `abilities.json` names an `icon` sprite from
`assets/sprite_sets/player_effects.json`. The editable placeholder sprites
appear on level-up cards and in the ability HUD.

## Sprite editor style

The Style button and a shape's Edit menu provide red, green, and blue sliders.
Drag a slider or enter a channel value from 0 to 255, then choose Apply.
Thickness 0 fills shapes; lines require a thickness of at least 1.
