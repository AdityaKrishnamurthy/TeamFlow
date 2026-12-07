# Notes 012 — Kanban Board, Optimistic Concurrency UI & Real-Time Sync

## Concepts Used

1. **Pure Board State Reconciliation (`frontend/src/lib/board/board-state.ts`)**
   - Separates sorting (`compareDecimalPosition` comparing arbitrary-precision Postgres `NUMERIC(20,10)` decimal strings without IEEE-754 float precision loss), column grouping (`groupTasksByColumn`), optimistic move neighbor planning (`computeOptimisticMove`), and WebSocket event reduction (`applyRealtimeTaskEvent`) into pure functions independent of React state.
   - This keeps complex drag-and-drop and WebSocket convergence logic directly unit-testable in Vitest and cleanly separates rendering from business state transitions.

2. **Optimistic Moves, Fractional Neighbors & Conflict Rollback (`ProjectBoardView`)**
   - Uses `@dnd-kit/core` (`PointerSensor` with 6 px activation threshold + `KeyboardSensor` with `sortableKeyboardCoordinates`) plus screen-reader `Announcements` and `<DragOverlay>`.
   - Separates pointer drag listeners on the card wrapper from keyboard-trigger drag listeners on a dedicated grip button (`Reorder or move`), avoiding `Enter`/`Space` conflicts between opening the drawer and triggering `dnd-kit` keyboard drag.
   - Before calling `POST /projects/{id}/tasks/{task_id}/move` with `If-Match: "<version>"` and `{ status, prev_task_id, next_task_id }`, the board snapshots existing tasks and shifts the card optimistically. On `200`, the server's authoritative `position` and bumped `version` overwrite the temporary midpoint; on `409 Conflict`, `err.current` restores server truth with an alert; on network failure, the snapshot reverts seamlessly.

3. **Real-Time WebSocket Cache Updates (`useProjectRealtime`)**
   - Subscribes to `/projects/{project_id}/ws?token=...`, replies `{"type": "pong"}` to server heartbeats to keep the Redis `EX 30` presence TTL alive, updates `<PresenceAvatars>`, and patches TanStack Query caches (`mapTaskPagesCache`) cleanly.
   - **Out-of-order & echo safety:** Events whose `version <= existing.version` are ignored (`applyRealtimeTaskEvent`), preventing stale messages or own-mutation echoes from reverting newer local state while still allowing concurrent sessions by the same user in another tab to converge.

4. **Task Detail Drawer (`?task=<id>`) & Side-by-Side 409 Conflict UI (`TaskDetailDrawer`)**
   - Opening a card syncs `?task=<id>` into the URL so deep links from assignment emails work on load.
   - `<TaskEditForm key={`${task.id}-${task.version}`}>` remounts cleanly when the server version advances without `useEffect` `setState` cascades. On a `409 Conflict` from `PATCH`, the user's unsaved draft remains visible alongside options to **Load latest version** or **Overwrite with my edits** using `conflictTask.version`.

5. **URL-Synced Debounced Filters & Shortcuts**
   - Search (`q`, debounced 250 ms), priority (`priority`), and assignee (`assignee`) filters sync cleanly with URL query parameters alongside `?task=`, pair with cursor pagination (`useInfiniteQuery` + `Load more tasks`), and support keyboard shortcuts (`c` new task, `/` search focus, `Esc` dismiss) that ignore active form inputs.

---

## Interview Q&A

1. **Why compare fractional `position` strings with custom string math instead of `parseFloat()`?**
   Repeated midpoint splits (`65536`, `32768`, ..., `1e-10`) quickly exceed IEEE-754 float precision in JS if two neighbors share many leading digits. Comparing sign, integer length/value, and padded fractional digits preserves Postgres `NUMERIC(20,10)` total ordering cleanly.

2. **How do you handle a `409 Conflict` differently for drag-and-drop vs editing text in a drawer?**
   A card move has no unsaved text draft—snapping cleanly to the server's `err.current` state and notifying the user keeps the board truthful immediately. In a form drawer with unsaved prose, wiping the form automatically would lose the user's typing, so keeping their draft and letting them inspect/load latest or overwrite protects their work.

3. **How do you prevent WebSocket echoes or delayed messages from reverting an optimistic move?**
   Every board event carries the entity's monotonic integer `version`. When our HTTP response succeeds, cache stores `v(N+1)`. Any incoming WebSocket frame with `version <= existing.version` is ignored cleanly in `applyRealtimeTaskEvent`.

4. **Why separate `PointerSensor` (6 px distance) + whole-card drag from the keyboard drag grip button?**
   Without a distance threshold, clicking a card to open details fires drag immediately. Without separating keyboard activation from the card title button, pressing `Space` to click/activate collides with `dnd-kit`'s default `Space` drag pickup. Separate focusable targets keep both mouse drag and keyboard navigation clean.

5. **How does TanStack Query `useInfiniteQuery` keep large boards fast while supporting real-time updates?**
   Fetching with opaque cursor pagination (`limit: 100`) keeps board payloads small even when a project holds thousands of tasks, and `mapTaskPagesCache` updates matching task items across pages in place on WebSocket events without triggering full-list refetches.
