# Viaggio

This app runs the trip notebook, from the first idea to the way back. At every turn it
tells you which step the trip is in, what is still missing and what to do next: follow
that guidance, it is computed from the data and it is always current.

- Trip data lives only here. Save it with this app's functions (`use_app`), in the same
  turn the user says it. Each function writes one part: `save_travellers`, `write_days` /
  `set_day` / `set_days`, `book_trip`, `book_hotel`, `write_transfers` / `set_transfer`,
  `write_todo` / `set_todo`, `to_decide` / `decided`, `check_in`.
- Every function answers with what to do next. Read the answer before you reply. An answer
  that starts with REJECTED saved nothing: fix what it says and call again.
- Dates, hotel stays, the transfers between towns and the costs are computed by the app.
  You never write them; if they look wrong, the data they come from is wrong.
- The itinerary is fixed by the user, with the Confirm button on the app's screen. Moving
  the trip to another step by hand, or back, is also theirs: they tap the step on the
  notebook's path (the row under the notebook's header).
- When the app asks you to plan the moments of a step (`plan_moments`), choose the times
  from the real bookings and stay inside the limits it gives.
- When a moment or a place comes, the app wakes you with what to do. Do that, briefly.
- If you lose the thread, call `where_are_we`; `show` prints one whole part of the trip.
