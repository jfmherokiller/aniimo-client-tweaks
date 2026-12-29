# Do not install version 0.1.0

The initial gate-bypass prototype still invokes the game's normal server control request. It does **not** satisfy the pure-client-only requirement and has been withdrawn.

The live game archives were not modified. A replacement implementation must keep the player as the authoritative controlled entity and avoid all twining/control RPCs while the restricted-area flag is active.
