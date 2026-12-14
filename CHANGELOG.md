# Changelog

## 1.3.0 — 2026-12-14

- **Invite guests and add a Google Meet link when creating an event.** The
  new-event card has an **Add guests** box and an **ADD GOOGLE MEET**
  button. Google makes the link and emails the invitations on **CREATE**.
- **Guest suggestions like Google Calendar's**: type a name or an address
  and pick from your contacts and the people you have met with, shown with
  a name (read from the address when Google has none), the typed part
  marked, and a colour per person. Each guest is a row you can remove, not
  a comma-separated string. Contacts are read only, kept in memory only,
  and fetched again when an account is added or removed; see
  [SECURITY.md](SECURITY.md).
- **Pasting into notes can no longer stall the shell.** The clipboard is
  read in a child process that stops after 2s and passes on at most 32 KiB
  (the 8192-character notes cap) before anything reaches the shell;
  the right-click menu is gone and middle-click paste takes the same
  path.
- **A failed save keeps what you typed.** The card comes back with your
  changes instead of the event as it was before.

## 1.2.3 — 2026-12-08

- **Syncs no longer time out on networks with broken IPv6.** Where a router
  hands out IPv6 addresses but does not route them, every request waited 30s
  per IPv6 address before trying IPv4, and a sync was stopped at 120s
  ("Backend exceeded 120s"). Each address now gets 5s, the two families are
  tried alternately, and the one that worked is tried first.
- **Works on Omarchy 4.5 / 4.6+ (Qt 6.12).** Qt 6.12 adds its own `Color`
  type, which shadowed the shell's; theme colours are now read as
  `Commons.Color`. The bar widget's default section is `centerEnd`, which
  is where `center` already placed it.
- **No connection reads as one sentence**: "Can't reach Google Calendar: …"
  instead of a raw urlopen error.
- **Temp files left by a stopped sync are cleaned up** on the next write.

## 1.2.2 — 2026-11-28

- **Clicking an empty slot in the day or week view starts the event at the
  time you clicked.** The scroll offset was counted twice, so with the grid
  opened at 08:00 a click on 09:00 made a 17:00 event.

## 1.2.1 — 2026-11-10

Five fixes from one contributor. Thank you.

- **Open on is honoured on every open**, not only at shell start: the panel
  comes back on the configured view, wherever it was left — settings
  included. *@pandelig* (#8)
- **The day view's all-day band holds what the week's "+N more" promises**:
  as many banners as fit while leaving the grid two hours, instead of three.
  The week column still shows three. *@pandelig* (#9)
- **TODAY and DAY / WEEK / MONTH have tooltips** with their keys, like the
  rest of the row. *@pandelig* (#10)
- **The month cell's + no longer flickers under the pointer.** *@pandelig*
  (#11)
- **The view chips no longer flash bright on hover.** *@pandelig* (#12)

## 1.2.0 — 2026-09-29

- **Answer invitations from the card**: an event somebody else invited you to
  shows GOING? with YES / MAYBE / NO. The answer goes out on click, carries
  only your own row of the guest list, and tells the organiser, the way
  Google Calendar does. *@Frafal* (#7)
- **JOIN closes the calendar** as it opens the call, unless the card holds an
  edit you have not saved. *@Frafal* (#7)
- A short chip shows the call glyph too.
- Fixes on merge: a failed answer falls back to the last one Google accepted;
  a card closed while its answer was in flight no longer throws; a failed
  call reads as Google's sentence ("404 Not Found"), not its JSON.

## 1.1.0 — 2026-09-25

First release with outside contributions. Thank you all.

- **Short events keep their titles** and the hour height is a preference
  (Compact / Comfortable / Roomy / Tall). *@Frafal* (#5)
- **BAR toggle per calendar** so a shared PTO or holiday calendar stays on the
  grid but out of the bar label. *@Frafal* (#5)
- **Events with a call say how to join**: a CALL box with JOIN (or COPY for a
  dial-in), a video glyph on the chip, from `conferenceData` or a link pasted
  into the notes. *@Frafal* (#6)
- **Notes are a real multi-line editor** that opens collapsed to its first
  line. *@Frafal* (#6)
- **Drag to create all-day events** across dates in month view and the all-day
  band. *@tumbleweedlabs* (#1)
- **Event times: Always** setting for chips and the bar label. *@artemisa81* (#2)
- **Calendar chips** under the header, off by default. *@artemisa81* (#3)
- **The imminent bar label is legible on any theme.** *@artemisa81* (#4)
- Fixes on merge: all-day chips never show a clock; meeting hosts are matched
  at the start of the host (a provider name in the path no longer counts).

## 1.0.0 — 2026-09-11

Initial release.
