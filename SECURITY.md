# Security

What the plugin reads and writes:

- **Calendars and events**, through the Google Calendar API, with the token
  GNOME Online Accounts holds. The last sync can be cached in
  `~/.local/state/omagoocal/` (`0600` in a `0700` folder); settings turn
  that off.
- **Contacts, read-only**, for guest suggestions in the new-event editor:
  names and email addresses from your Google contacts (CardDAV, the scope
  GOA's Contacts switch grants) and the guest lists of your own events.
  Held in memory for the shell session only, never written to disk.
- **Invitations**: creating an event with guests makes Google email them,
  and **ADD GOOGLE MEET** makes Google create a Meet link. Nothing else is
  sent on your behalf.

The backend only ever sends the token to `https://www.googleapis.com/calendar/v3/`
and `https://www.googleapis.com/carddav/v1/principals/`; any other URL is
refused before a request is made.

The plugin handles Google OAuth tokens (via GNOME Online Accounts) and
calendar text. If you find a way to leak a token, run code, or make the panel
open something it should not, please report it privately through
[GitHub security advisories](https://github.com/huligabuliga/Omagoocal/security/advisories/new)
rather than a public issue. The hardening rules are listed in
[CONTRIBUTING.md](CONTRIBUTING.md).
