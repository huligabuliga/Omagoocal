import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Create, edit and delete, in a card over the calendar rather than a second
// window — the event stays in the context you opened it from.
//
// Times are typed, not spun. "9", "930", "9:30" and "9pm" all land, and the
// Save button stays dead until both ends parse, so a typo can never reach
// Google as a silently wrong timestamp.
Item {
  id: root
  property var panel: null

  readonly property var draft: panel.editing
  readonly property bool isNew: !draft || !draft.id

  // Text lives in the fields themselves. Binding a field's `text` to a
  // property the field also writes back to is the classic QML two-way trap;
  // reading the ids instead keeps one copy of every string.
  property bool allDay: draft ? draft.allDay === true : false
  property string colorId: draft ? String(draft.colorId || "") : ""
  property string calendarKey: draft ? draft.account + "\t" + draft.calendarId : ""

  readonly property var writableCalendars: panel.calendars.filter(function(c) {
    return c.writable && c.enabled
  })

  // The one way into this event's call. An invitation's boilerplate carries
  // half a dozen links on hosts worth recognising; the join link is the one
  // worth a box.
  readonly property var meeting: draft ? Model.primaryMeeting(draft) : null

  // The notes open closed. A card that opens at the height of somebody's
  // invitation boilerplate is a card you scroll past to reach Save.
  property bool notesExpanded: false

  // A new event can bring its own call and its own guests. Both go out with
  // CREATE; Google makes the Meet link and mails the invitations.
  property bool meet: draft ? draft.meet === true : false

  // Guests are people, not a string: each one picked from the suggestions
  // or typed and confirmed with Enter, then listed with a way to take them
  // off again — the way Google's own card does it.
  // A failed CREATE hands back addresses; their names are looked up again.
  property var guests: draft && draft.guests ? draft.guests.map(function(e) {
    for (var i = 0; i < panel.contacts.length; i++)
      if (panel.contacts[i].email === e) return panel.contacts[i]
    return { name: "", email: e }
  }) : []
  readonly property var suggestions: isNew
    ? Model.matchContacts(panel.contacts, guestInput.text,
                          // You organise it; you are not your own guest.
                          guests.map(function(g) { return g.email }).concat([calendarKey.split("\t")[0]]), 5)
    : []
  property int pick: 0
  readonly property string pendingGuest: guestInput.text.trim().toLowerCase()

  function addGuest(person) {
    var email = String(person.email).toLowerCase()
    for (var i = 0; i < guests.length; i++)
      if (guests[i].email === email) { guestInput.text = ""; return }
    guests = guests.concat([{ name: person.name || "", email: email }])
    guestInput.text = ""
  }

  function removeGuest(email) {
    guests = guests.filter(function(g) { return g.email !== email })
  }

  // Enter, Tab, comma: take the highlighted suggestion, or what was typed
  // when it is a whole address. False when there was nothing to take.
  function takeGuest() {
    if (suggestions.length) { addGuest(suggestions[Math.min(pick, suggestions.length - 1)]); return true }
    if (Model.isEmail(pendingGuest)) { addGuest({ email: pendingGuest }); return true }
    return false
  }

  // ---- Paste into the notes, bounded. The native control reads the
  //      clipboard on the shell's own thread, however slow or large the
  //      offer; this reads it in a child process, gives up after 2s, and
  //      keeps at most what the backend would save anyway.
  readonly property int pasteLimit: 8192          // MAX_DESCRIPTION in omagoocal
  property var pasteLines: []
  property int pasteUnits: 0
  property bool pasteFull: false
  property bool pasteDropped: false

  function pasteNotes(primary) {
    if (pasteProc.running) return
    pasteLines = []; pasteUnits = 0; pasteFull = false; pasteDropped = false
    pasteProc.command = ["/usr/bin/wl-paste", "--no-newline", "--type", "text"]
      .concat(primary ? ["--primary"] : [])
    pasteProc.running = true
  }

  Process {
    id: pasteProc
    stdout: SplitParser {
      onRead: function(data) {
        if (root.pasteFull || root.pasteDropped) return
        var room = root.pasteLimit - root.pasteUnits
        if (data.length + 1 > room) {               // keep what fits, stop reading
          root.pasteLines.push(data.slice(0, Math.max(0, room)))
          root.pasteFull = true
          pasteProc.signal(9)
          return
        }
        root.pasteUnits += data.length + 1
        root.pasteLines.push(data)
      }
    }
    onExited: function(code) {
      // Not text, an empty clipboard, or out of time: nothing is pasted.
      if (root.pasteDropped || (code !== 0 && !root.pasteFull)) return
      var text = root.pasteLines.join("\n")
      if (notesArea.selectedText !== "") notesArea.remove(notesArea.selectionStart, notesArea.selectionEnd)
      notesArea.insert(notesArea.cursorPosition, text)
    }
  }

  Timer {
    interval: 2000
    running: pasteProc.running
    onTriggered: { root.pasteDropped = true; pasteProc.signal(9) }
  }

  function expandNotes() {
    notesExpanded = true
    notesArea.forceActiveFocus()
    // At the top, which is where the note starts and where the collapsed
    // line left off.
    notesArea.cursorPosition = 0
  }

  // Your answer to the invitation, when this is one. Held here rather than
  // written into the draft: replacing `panel.editing` would re-run every
  // field's binding and throw away whatever has been typed.
  readonly property bool invited: !!(draft && draft.attendance && draft.attendance.email)
  // The last answer Google accepted, and the one on screen, which moves
  // first; a failed click falls back to the former.
  property string confirmed: invited ? String(draft.attendance.response || "needsAction") : ""
  property string response: confirmed

  function answer(value) {
    if (!invited || value === response) return
    response = value                     // the button moves first; Google catches up
    panel.respond(draft, value,
                  // `root` is null once the card has closed under the request.
                  function() { if (root) root.confirmed = value },
                  // A later click still in flight is not undone by this one failing.
                  function() { if (root && root.response === value) root.response = root.confirmed })
  }

  // What the fields held when the card opened. JOIN takes the card away
  // with the calendar, and an edit nobody saved must not go with it.
  function fields() {
    return JSON.stringify([titleField.text, startDayField.text, startTimeField.text,
                           endDayField.text, endTimeField.text, locationField.text,
                           notesArea.text, allDay, colorId, calendarKey, meet,
                           JSON.stringify(guests), guestInput.text])
  }
  property string pristine: ""
  Component.onCompleted: {
    pristine = fields()
    if (isNew && panel.store) panel.store.loadContacts()
  }

  readonly property var parsedStart: {
    var day = Model.parseDayInput(startDayField.text)
    if (!day) return null
    if (allDay) return day
    var time = Model.parseTimeInput(startTimeField.text)
    return time ? Model.combine(day, time) : null
  }

  readonly property var parsedEnd: {
    var day = Model.parseDayInput(endDayField.text)
    if (!day) return null
    if (allDay) return day
    var time = Model.parseTimeInput(endTimeField.text)
    return time ? Model.combine(day, time) : null
  }

  readonly property string problem: {
    if (!Model.parseDayInput(startDayField.text)) return "Start date must look like 2026-09-10."
    if (!allDay && !Model.parseTimeInput(startTimeField.text)) return "Start time must look like 9:30, 930 or 9pm."
    if (!Model.parseDayInput(endDayField.text)) return "End date must look like 2026-09-10."
    if (!allDay && !Model.parseTimeInput(endTimeField.text)) return "End time must look like 9:30, 930 or 9pm."
    if (parsedEnd < parsedStart) return "The event ends before it starts."
    if (!calendarKey) return "Pick a calendar."
    return guestProblem
  }

  // Half a name in the box is a guest not yet chosen; creating now would
  // quietly leave them off the invitation.
  readonly property string guestProblem: pendingGuest !== "" && !Model.isEmail(pendingGuest)
    ? (suggestions.length ? "Pick a guest from the list, or clear the box."
                          : "\"" + guestInput.text.trim() + "\" is not an email address.")
    : ""

  function commit() {
    if (problem !== "") return
    var parts = calendarKey.split("\t")
    var out = {
      id: draft.id,
      account: parts[0],
      calendarId: parts[1],
      title: titleField.text.trim(),
      allDay: allDay,
      startAt: parsedStart,
      endAt: parsedEnd
    }
    // Send only what changed. An untouched description must reach Google
    // byte for byte — the editor round-trips one now, but a note it never
    // loaded, or one Google stores rich text for, is still not ours to
    // rewrite by sending it back.
    if (locationField.text.trim() !== String(draft.location || "")) out.location = locationField.text.trim()
    if (notesArea.text !== String(draft.description || "")) out.description = notesArea.text
    if (colorId !== String(draft.colorId || "")) out.colorId = colorId
    if (isNew) {
      out.meet = meet
      // A whole address still in the box is meant, not forgotten.
      var list = guests.map(function(g) { return g.email })
      if (Model.isEmail(pendingGuest) && list.indexOf(pendingGuest) === -1) list.push(pendingGuest)
      out.guests = list
    }
    panel.saveEvent(out)
  }

  // Nudging the end along with the start is what everyone means: moving a
  // meeting an hour later does not make it an hour longer.
  function shiftEnd(previousStart) {
    if (!previousStart || !parsedStart || !parsedEnd) return
    if (previousStart.getTime() === parsedStart.getTime()) return
    var span = parsedEnd.getTime() - previousStart.getTime()
    if (span <= 0) return
    setEnd(new Date(parsedStart.getTime() + span))
  }

  function setDuration(minutes) {
    if (!parsedStart) return
    setEnd(new Date(parsedStart.getTime() + minutes * 60000))
  }

  function setEnd(moment) {
    endDayField.text = Model.dayKey(moment)
    endTimeField.text = Model.clockLabel(moment, false)
  }

  // ---- Scrim. Clicking outside is a cancel; the card swallows its own
  //      clicks so a stray press inside never dismisses a half-typed event.
  Rectangle {
    anchors.fill: parent
    color: Util.alpha(Commons.Color.popups.background, 0.82)

    MouseArea {
      anchors.fill: parent
      onClicked: root.panel.editing = null
    }
  }

  Rectangle {
    id: card
    anchors.centerIn: parent
    width: Math.min(parent.width - Style.space(80), Style.space(460))
    height: Math.min(parent.height - Style.space(40), form.implicitHeight + Style.space(44))
    color: Commons.Color.popups.background
    radius: Style.cornerRadius
    border.width: 1
    border.color: Util.alpha(root.panel.ink, 0.22)

    // The card arrives from slightly below and slightly small. Anything more
    // theatrical gets tiring by the tenth event of the week.
    scale: 0.97
    opacity: 0
    Component.onCompleted: { scale = 1; opacity = 1 }
    Behavior on scale { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
    Behavior on opacity { NumberAnimation { duration: 160 } }

    MouseArea { anchors.fill: parent }

    // The chosen colour bleeds along the top edge of the card, so the swatch
    // you picked is visible while you keep typing.
    Rectangle {
      width: parent.width
      height: Style.space(3)
      radius: parent.radius
      color: {
        for (var i = 0; i < Model.EVENT_COLORS.length; i++)
          if (Model.EVENT_COLORS[i].id === root.colorId && Model.EVENT_COLORS[i].hex)
            return Model.EVENT_COLORS[i].hex
        return root.draft ? root.draft.color : Commons.Color.accent
      }
      Behavior on color { ColorAnimation { duration: 180 } }
    }

    Flickable {
      id: flick
      anchors.fill: parent
      anchors.margins: Style.space(22)
      contentHeight: form.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      interactive: contentHeight > height

      Column {
        id: form
        width: parent.width
        spacing: Style.space(12)

        Text {
          text: root.isNew ? "NEW EVENT" : "EDIT EVENT"
          color: root.panel.faint
          font.family: root.panel.mono
          font.pixelSize: Style.font.caption
          font.letterSpacing: 2.0
        }

        TextField {
          id: titleField
          width: parent.width
          text: root.draft ? root.draft.title : ""
          placeholderText: "Title"
          foreground: root.panel.ink
          font.pixelSize: Style.font.title
          Component.onCompleted: { forceActiveFocus(); selectAll() }
          Keys.onEscapePressed: root.panel.editing = null
        }

        Toggle {
          width: parent.width
          label: "All day"
          checked: root.allDay
          foreground: root.panel.ink
          fontFamily: root.panel.mono
          onClicked: root.allDay = !root.allDay
        }

        // ---- When.
        Grid {
          width: parent.width
          columns: 2
          columnSpacing: Style.space(8)
          rowSpacing: Style.space(6)

          Column {
            width: (form.width - Style.space(8)) / 2
            spacing: Style.space(3)

            Text {
              text: "STARTS"
              color: root.panel.faint
              font.family: root.panel.mono
              font.pixelSize: Style.font.caption
              font.letterSpacing: 1.4
            }

            Row {
              spacing: Style.space(5)

              TextField {
                id: startDayField
                width: root.allDay ? (form.width - Style.space(8)) / 2 : Style.space(112)
                text: root.draft ? Model.dayKey(root.draft.startAt) : ""
                foreground: root.panel.ink
                // Snapshot on focus, not as a binding: a binding tracks the
                // value being edited, so it would always agree with the new
                // start and the end would never follow it.
                property var previous: null
                onActiveFocusChanged: if (activeFocus) previous = root.parsedStart
                onEditingFinished: { root.shiftEnd(previous); previous = null }
              }

              TextField {
                id: startTimeField
                visible: !root.allDay
                width: Style.space(62)
                text: root.draft ? Model.clockLabel(root.draft.startAt, false) : ""
                foreground: root.panel.ink
                property var previous: null
                onActiveFocusChanged: if (activeFocus) previous = root.parsedStart
                onEditingFinished: { root.shiftEnd(previous); previous = null }
              }
            }
          }

          Column {
            width: (form.width - Style.space(8)) / 2
            spacing: Style.space(3)

            Text {
              text: "ENDS"
              color: root.panel.faint
              font.family: root.panel.mono
              font.pixelSize: Style.font.caption
              font.letterSpacing: 1.4
            }

            Row {
              spacing: Style.space(5)

              TextField {
                id: endDayField
                width: root.allDay ? (form.width - Style.space(8)) / 2 : Style.space(112)
                // Inclusive: what Google calls the 17th, a person calls the
                // 16th. Saving converts back.
                text: root.draft ? Model.dayKey(Model.inclusiveEndDay(root.draft)) : ""
                foreground: root.panel.ink
              }

              TextField {
                id: endTimeField
                visible: !root.allDay
                width: Style.space(62)
                text: root.draft ? Model.clockLabel(root.draft.endAt, false) : ""
                foreground: root.panel.ink
              }
            }
          }
        }

        // Most events are one of four lengths. Typing an end time is the
        // exception, so the exception is what gets the keyboard.
        Row {
          visible: !root.allDay
          spacing: Style.space(4)

          Repeater {
            model: [{ label: "15m", m: 15 }, { label: "30m", m: 30 },
                    { label: "1h", m: 60 }, { label: "2h", m: 120 }]

            Button {
              required property var modelData
              text: modelData.label
              foreground: root.panel.dim
              accent: Commons.Color.accent
              fontFamily: root.panel.mono
              fontSize: Style.font.caption
              bordered: true
              onClicked: root.setDuration(modelData.m)
            }
          }
        }

        // ---- Guests and a call, for a new event. Guests first, as Google
        //      orders them; the call is one small button, not a whole row.
        Column {
          width: parent.width
          visible: root.isNew
          spacing: Style.space(2)

          TextField {
            id: guestInput
            width: parent.width
            placeholderText: "Add guests"
            foreground: root.panel.ink
            onTextChanged: root.pick = 0
            Keys.onEscapePressed: root.panel.editing = null
            Keys.onPressed: function(event) {
              var k = event.key
              if (k === Qt.Key_Down && root.suggestions.length) {
                root.pick = Math.min(root.pick + 1, root.suggestions.length - 1); event.accepted = true
              } else if (k === Qt.Key_Up && root.suggestions.length) {
                root.pick = Math.max(root.pick - 1, 0); event.accepted = true
              } else if ((k === Qt.Key_Return || k === Qt.Key_Enter) && !(event.modifiers & Qt.ControlModifier)) {
                if (text !== "") { root.takeGuest(); event.accepted = true }
              } else if (k === Qt.Key_Tab || k === Qt.Key_Comma || k === Qt.Key_Semicolon) {
                if (text !== "") event.accepted = root.takeGuest() || k !== Qt.Key_Tab
              } else if (k === Qt.Key_Backspace && text === "" && root.guests.length) {
                root.guests = root.guests.slice(0, -1); event.accepted = true
              }
            }
          }

          // Said where you are typing, not at the foot of the card. Quiet
          // while you are still in the box; red once you have left it.
          Text {
            width: parent.width
            visible: root.guestProblem !== "" && root.suggestions.length === 0
            text: root.guestProblem
            color: guestInput.activeFocus ? root.panel.dim : Commons.Color.urgent
            wrapMode: Text.Wrap
            font.family: root.panel.mono
            font.pixelSize: Style.font.caption
          }

          // Who is invited so far.
          Repeater {
            model: root.guests

            Item {
              id: guestRow
              required property var modelData
              readonly property string shownName: Model.guestName(modelData)
              width: parent.width
              height: Style.space(34)

              Avatar { id: rowAvatar; person: guestRow.modelData; anchors.verticalCenter: parent.verticalCenter }

              Text {
                anchors.left: rowAvatar.right
                anchors.leftMargin: Style.space(9)
                anchors.right: removeGlyph.left
                anchors.rightMargin: Style.space(8)
                anchors.verticalCenter: parent.verticalCenter
                text: guestRow.shownName
                  ? guestRow.shownName + "  ·  " + guestRow.modelData.email
                  : guestRow.modelData.email
                textFormat: Text.PlainText
                color: root.panel.ink
                font.family: root.panel.mono
                font.pixelSize: Style.font.bodySmall
                elide: Text.ElideRight
              }

              Text {
                id: removeGlyph
                anchors.right: parent.right
                anchors.rightMargin: Style.space(4)
                anchors.verticalCenter: parent.verticalCenter
                text: "󰅖"
                color: remove.containsMouse ? Commons.Color.urgent : root.panel.faint
                font.family: root.panel.mono
                font.pixelSize: Style.font.body

                MouseArea {
                  id: remove
                  anchors.fill: parent
                  anchors.margins: -Style.space(5)
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.removeGuest(guestRow.modelData.email)
                }
              }
            }
          }
        }

        Button {
          visible: root.isNew
          iconText: "󰕧"
          text: root.meet ? "GOOGLE MEET  󰅖" : "ADD GOOGLE MEET"
          selected: root.meet
          bordered: true
          foreground: root.meet ? Commons.Color.accent : root.panel.dim
          accent: Commons.Color.accent
          fontFamily: root.panel.mono
          fontSize: Style.font.caption
          tooltipText: root.meet ? "The link is made when you create the event" : ""
          onClicked: root.meet = !root.meet
        }

        // ---- Your answer, when somebody else invited you.
        //
        //      Sent the moment it is clicked, not with Save: it is a reply to
        //      the organiser, not an edit to the event.
        Item {
          width: parent.width
          height: rsvpRow.implicitHeight
          visible: root.invited

          Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: root.response === "needsAction" ? "GOING?  ·  NOT ANSWERED" : "GOING?"
            color: root.panel.faint
            font.family: root.panel.mono
            font.pixelSize: Style.font.caption
            font.letterSpacing: 1.4
          }

          Row {
            id: rsvpRow
            anchors.right: parent.right
            spacing: Style.space(4)

            Repeater {
              model: [{ label: "YES", value: "accepted" },
                      { label: "MAYBE", value: "tentative" },
                      { label: "NO", value: "declined" }]

              Button {
                required property var modelData
                readonly property bool picked: root.response === modelData.value
                text: modelData.label
                selected: picked
                foreground: picked ? Commons.Color.accent : root.panel.dim
                accent: Commons.Color.accent
                fontFamily: root.panel.mono
                fontSize: Style.font.caption
                bordered: true
                onClicked: root.answer(modelData.value)
              }
            }
          }
        }

        // ---- The call, when there is one.
        //
        //      Read-only: the link is Google's, or somebody's paste into the
        //      description, and neither is this card's to rewrite. What it
        //      is here for is the one click that gets you into the meeting —
        //      which used to mean opening the event on the web to find it.
        Column {
          id: callBox
          width: parent.width
          visible: root.meeting !== null
          spacing: Style.space(6)

          PanelSeparator { width: parent.width; foreground: root.panel.ink }

          Text {
            text: "CALL"
            color: root.panel.faint
            font.family: root.panel.mono
            font.pixelSize: Style.font.caption
            font.letterSpacing: 1.4
          }

          Rectangle {
            width: parent.width
            height: Math.max(Style.space(40), rowText.implicitHeight + Style.space(14))
            radius: Style.cornerRadius > 0 ? Style.space(3) : 0
            color: Util.alpha(root.panel.ink, 0.06)
            border.width: 1
            border.color: Util.alpha(root.panel.ink, 0.14)

            Text {
              id: rowGlyph
              anchors.left: parent.left
              anchors.leftMargin: Style.space(9)
              anchors.verticalCenter: parent.verticalCenter
              text: !root.meeting ? ""
                  : root.meeting.kind === "phone" ? "󰏲"
                  : root.meeting.kind === "video" ? "󰕧" : "󰌷"
              color: Commons.Color.accent
              font.family: root.panel.mono
              font.pixelSize: Style.font.icon
            }

            Column {
              id: rowText
              anchors.left: rowGlyph.right
              anchors.leftMargin: Style.space(8)
              anchors.right: rowAction.left
              anchors.rightMargin: Style.space(8)
              anchors.verticalCenter: parent.verticalCenter
              spacing: 0

              Text {
                width: parent.width
                text: Model.meetingName(root.meeting)
                textFormat: Text.PlainText
                color: root.panel.ink
                font.family: root.panel.mono
                font.pixelSize: Style.font.bodySmall
                elide: Text.ElideRight
              }

              // Somebody else's URL, drawn as text and never as markup.
              Text {
                width: parent.width
                text: Model.meetingDetail(root.meeting)
                textFormat: Text.PlainText
                color: root.panel.dim
                font.family: root.panel.mono
                font.pixelSize: Style.font.caption
                elide: Text.ElideRight
              }
            }

            // A number cannot be joined, so it is offered as something to
            // paste into whatever you dial with instead.
            Button {
              id: rowAction
              property bool copied: false
              readonly property bool joinable: root.meeting !== null && root.meeting.openable

              anchors.right: parent.right
              anchors.rightMargin: Style.space(6)
              anchors.verticalCenter: parent.verticalCenter
              text: joinable ? "JOIN" : (copied ? "COPIED" : "COPY")
              tooltipText: root.meeting ? root.meeting.uri : ""
              foreground: joinable ? Commons.Color.accent : root.panel.dim
              accent: Commons.Color.accent
              fontFamily: root.panel.mono
              fontSize: Style.font.caption
              bordered: true
              onClicked: {
                if (!root.meeting) return
                if (joinable) root.panel.joinCall(root.meeting.uri, root.fields() !== root.pristine)
                else {
                  Quickshell.clipboardText = Model.meetingCopyText(root.meeting)
                  copied = true
                  revert.restart()
                }
              }

              Timer {
                id: revert
                interval: 1400
                onTriggered: rowAction.copied = false
              }
            }
          }
        }

        PanelSeparator { width: parent.width; foreground: root.panel.ink }

        // ---- Which calendar. Multi-account lives here: the list is every
        //      writable calendar across every connected account, labelled by
        //      account when there is more than one.
        Column {
          width: parent.width
          spacing: Style.space(3)

          Text {
            text: "CALENDAR"
            color: root.panel.faint
            font.family: root.panel.mono
            font.pixelSize: Style.font.caption
            font.letterSpacing: 1.4
          }

          Dropdown {
            width: parent.width
            showLabel: false
            fontFamily: root.panel.mono
            value: root.calendarKey
            options: root.writableCalendars.map(function(c) {
              return {
                value: c.account + "\t" + c.id,
                label: c.name + (root.panel.accounts.length > 1 ? "  ·  " + c.account : "")
              }
            })
            onChanged: function(v) { root.calendarKey = v }
          }
        }

        // ---- Colour, straight from Google's own event palette.
        Column {
          width: parent.width
          spacing: Style.space(5)

          Text {
            text: "COLOUR"
            color: root.panel.faint
            font.family: root.panel.mono
            font.pixelSize: Style.font.caption
            font.letterSpacing: 1.4
          }

          Flow {
            width: parent.width
            spacing: Style.space(6)

            Repeater {
              model: Model.EVENT_COLORS

              Rectangle {
                required property var modelData
                readonly property bool picked: root.colorId === modelData.id

                width: Style.space(20)
                height: Style.space(20)
                radius: Style.cornerRadius > 0 ? width / 2 : 0
                color: modelData.hex !== "" ? modelData.hex : "transparent"
                border.width: modelData.hex === "" ? 1 : 0
                border.color: Util.alpha(root.panel.ink, 0.4)
                scale: picked ? 1.0 : (swatch.containsMouse ? 1.08 : 0.82)

                Behavior on scale { NumberAnimation { duration: 130; easing.type: Easing.OutBack } }

                // The selected swatch is the full-size one; a ring around it
                // as well would be two marks saying the same thing.
                Text {
                  anchors.centerIn: parent
                  visible: modelData.hex === ""
                  text: "󰃉"
                  color: Util.alpha(root.panel.ink, 0.55)
                  font.family: root.panel.mono
                  font.pixelSize: Style.font.caption
                }

                MouseArea {
                  id: swatch
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.colorId = modelData.id

                  PanelToolTip {
                    visible: swatch.containsMouse
                    text: modelData.name
                  }
                }
              }
            }
          }
        }

        TextField {
          id: locationField
          width: parent.width
          text: root.draft ? root.draft.location : ""
          placeholderText: "Location"
          foreground: root.panel.ink
        }

        // ---- Notes. One line until you ask for the rest.
        //
        //      A description is a block of text and this was a single-line
        //      input. A single-line input scrolls to its cursor, so what it
        //      showed of a long note was the *end* of it — the last words of
        //      an invitation's footer, never the first words of what the
        //      meeting is. Collapsed it is now a label that starts where the
        //      note starts; expanded it is the whole thing, still editable.
        Column {
          width: parent.width
          spacing: Style.space(3)

          Item {
            width: parent.width
            height: notesLabel.implicitHeight

            Text {
              id: notesLabel
              anchors.left: parent.left
              text: "NOTES"
              color: root.panel.faint
              font.family: root.panel.mono
              font.pixelSize: Style.font.caption
              font.letterSpacing: 1.4
            }

            // Says how much is being kept back, not just that something is.
            Text {
              anchors.right: parent.right
              anchors.verticalCenter: notesLabel.verticalCenter
              readonly property int lines: Model.notesLineCount(notesArea.text)
              text: root.notesExpanded
                ? "COLLAPSE 󰅃"
                : (lines > 1 ? lines + " LINES 󰅀" : "EXPAND 󰅀")
              color: notesToggle.containsMouse ? Commons.Color.accent : root.panel.faint
              font.family: root.panel.mono
              font.pixelSize: Style.font.caption
              font.letterSpacing: 1.0

              MouseArea {
                id: notesToggle
                anchors.fill: parent
                anchors.margins: -Style.space(4)
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                  if (root.notesExpanded) root.notesExpanded = false
                  else root.expandNotes()
                }
              }
            }
          }

          // Collapsed: the first words, cut at the right edge rather than
          // scrolled past.
          BorderSurface {
            visible: !root.notesExpanded
            width: parent.width
            height: Style.space(30)
            radius: Style.cornerRadius
            color: Style.controlFill(false, notesPreview.containsMouse, root.panel.ink, Commons.Color.accent)
            borderSpec: Border.controlSpec(notesPreview.containsMouse ? "hover-cursor" : "normal",
                                           root.panel.ink, Commons.Color.accent)

            Text {
              anchors.fill: parent
              anchors.leftMargin: Style.spacing.controlPaddingX
              anchors.rightMargin: Style.spacing.controlPaddingX
              verticalAlignment: Text.AlignVCenter
              text: Model.notesPreview(notesArea.text) || "Notes"
              textFormat: Text.PlainText
              color: notesArea.text === "" ? Qt.darker(root.panel.ink, 1.6) : root.panel.ink
              font.family: Style.font.family
              font.pixelSize: Style.font.body
              elide: Text.ElideRight
            }

            MouseArea {
              id: notesPreview
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.IBeamCursor
              onClicked: root.expandNotes()
            }
          }

          // Expanded: the whole note. It stays loaded while collapsed, so a
          // paragraph typed and then folded away is still there to save.
          BorderSurface {
            visible: root.notesExpanded
            width: parent.width
            height: Style.space(150)
            radius: Style.cornerRadius
            color: Style.controlFill(notesArea.activeFocus, notesArea.hovered,
                                     root.panel.ink, Commons.Color.accent)
            borderSpec: Border.controlSpec(notesArea.activeFocus ? "focus"
                                             : (notesArea.hovered ? "hover-cursor" : "normal"),
                                           root.panel.ink, Commons.Color.accent)

            Flickable {
              anchors.fill: parent
              anchors.margins: Style.space(2)
              clip: true
              boundsBehavior: Flickable.StopAtBounds

              TextArea.flickable: TextArea {
                id: notesArea
                text: root.draft ? root.draft.description : ""
                placeholderText: "Notes"
                wrapMode: TextEdit.Wrap
                // Somebody else's text in an editable field is still
                // somebody else's text: never parsed as markup.
                textFormat: TextEdit.PlainText
                color: root.panel.ink
                placeholderTextColor: Qt.darker(root.panel.ink, 1.6)
                selectionColor: Style.selectionFillFor(root.panel.ink, Commons.Color.accent)
                selectedTextColor: root.panel.ink
                font.family: Style.font.family
                font.pixelSize: Style.font.body
                leftPadding: Style.spacing.controlPaddingX
                rightPadding: Style.spacing.controlPaddingX
                topPadding: Style.spacing.inputPaddingY
                bottomPadding: Style.spacing.inputPaddingY
                background: null
                Keys.onEscapePressed: root.panel.editing = null
                // Every way in from the clipboard goes through pasteNotes.
                ContextMenu.menu: null
                Keys.onPressed: function(event) {
                  if (event.matches(StandardKey.Paste)
                      || (event.key === Qt.Key_Insert && (event.modifiers & Qt.ShiftModifier))) {
                    root.pasteNotes(false); event.accepted = true
                  }
                }
                MouseArea {
                  anchors.fill: parent
                  acceptedButtons: Qt.MiddleButton
                  onClicked: root.pasteNotes(true)
                }
              }

              ScrollBar.vertical: ScrollBar { }
            }
          }
        }

        Text {
          width: parent.width
          // A guest problem is already shown under the guest box.
          visible: root.problem !== "" && titleField.text !== "" && root.problem !== root.guestProblem
          text: root.problem
          color: Commons.Color.urgent
          wrapMode: Text.Wrap
          font.family: root.panel.mono
          font.pixelSize: Style.font.caption
        }

        PanelSeparator { width: parent.width; foreground: root.panel.ink }

        Item {
          width: parent.width
          height: actions.implicitHeight

          Button {
            anchors.left: parent.left
            visible: !root.isNew
            text: "DELETE"
            foreground: Commons.Color.urgent
            accent: Commons.Color.urgent
            fontFamily: root.panel.mono
            fontSize: Style.font.caption
            bordered: true
            onClicked: confirmDelete.opened = true
          }

          Row {
            id: actions
            anchors.right: parent.right
            spacing: Style.space(6)

            Button {
              text: "CANCEL"
              foreground: root.panel.dim
              fontFamily: root.panel.mono
              fontSize: Style.font.caption
              onClicked: root.panel.editing = null
            }

            Button {
              text: root.isNew ? "CREATE" : "SAVE"
              enabled: root.problem === ""
              opacity: enabled ? 1 : 0.4
              foreground: Commons.Color.accent
              accent: Commons.Color.accent
              fontFamily: root.panel.mono
              fontSize: Style.font.caption
              bordered: true
              onClicked: root.commit()
            }
          }
        }

        Item { width: 1; height: Style.space(2) }
      }
    }
  }

  // ---- Guest suggestions float over the card, under the guest box, so the
  //      form does not jump as you type. Outside the Flickable: its clip
  //      would cut the list off at the card's edge.
  Rectangle {
    id: suggestBox
    visible: root.suggestions.length > 0 && guestInput.activeFocus
    z: 10
    x: card.x + Style.space(22) - Style.space(4)
    width: card.width - 2 * Style.space(22) + 2 * Style.space(4)
    // mapToItem is not a binding; naming what moves the box keeps it in step.
    y: {
      flick.contentY; form.implicitHeight; card.y; card.height
      return guestInput.mapToItem(root, 0, guestInput.height).y + Style.space(4)
    }
    height: suggestList.implicitHeight + 2 * Style.space(4)
    color: Commons.Color.popups.background
    radius: Style.cornerRadius > 0 ? Style.space(6) : 0
    border.width: 1
    border.color: Util.alpha(root.panel.ink, 0.22)

    Column {
      id: suggestList
      x: Style.space(4)
      y: Style.space(4)
      width: parent.width - 2 * Style.space(4)
      spacing: Style.space(2)

      Repeater {
        model: root.suggestions

        Rectangle {
          id: suggestion
          required property var modelData
          required property int index
          readonly property string shownName: Model.guestName(modelData)
          width: parent.width
          height: Style.space(40)
          radius: Style.cornerRadius > 0 ? Style.space(3) : 0
          color: index === root.pick || hit.containsMouse
            ? Util.alpha(Commons.Color.accent, 0.16) : "transparent"
          border.width: index === root.pick ? 1 : 0
          border.color: Commons.Color.accent

          Avatar { id: sugAvatar; person: suggestion.modelData; x: Style.space(8); anchors.verticalCenter: parent.verticalCenter }

          Column {
            anchors.left: sugAvatar.right
            anchors.leftMargin: Style.space(9)
            anchors.right: parent.right
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            // What you typed is bold, the way Google marks why a row is there.
            Text {
              width: parent.width
              text: Model.markMatch(suggestion.shownName || suggestion.modelData.email, guestInput.text, String(root.panel.ink))
              textFormat: Text.StyledText
              color: Util.alpha(root.panel.ink, 0.72)
              font.family: root.panel.mono
              font.pixelSize: Style.font.bodySmall
              elide: Text.ElideRight
            }
            Text {
              width: parent.width
              visible: suggestion.shownName !== ""
              text: Model.markMatch(suggestion.modelData.email, guestInput.text, String(root.panel.ink))
              textFormat: Text.StyledText
              color: root.panel.dim
              font.family: root.panel.mono
              font.pixelSize: Style.font.caption
              elide: Text.ElideRight
            }
          }

          MouseArea {
            id: hit
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: { root.addGuest(suggestion.modelData); guestInput.forceActiveFocus() }
          }
        }
      }
    }
  }

  // One colour per person, steady across cards, soft enough for any theme.
  component Avatar: Rectangle {
    property var person
    width: Style.space(24)
    height: width
    radius: width / 2
    color: Qt.hsla(Model.avatarHue(person ? person.email : ""), 0.55, 0.55, 0.45)
    Text {
      anchors.centerIn: parent
      text: String((parent.person && (Model.guestName(parent.person) || parent.person.email)) || "?").charAt(0).toUpperCase()
      color: root.panel.ink
      font.family: root.panel.mono
      font.pixelSize: Style.font.caption
      font.bold: true
    }
  }

  ConfirmDialog {
    id: confirmDelete
    anchors.fill: parent
    z: 10
    message: root.draft && String(root.draft.title).trim() !== ""
      ? "Delete \"" + root.draft.title + "\"?"
      : "Delete this event?"
    confirmText: "Delete"
    cancelText: "Keep"
    fontFamily: root.panel.mono
    foreground: root.panel.ink
    onConfirmed: {
      confirmDelete.opened = false
      root.panel.deleteEvent(root.draft)
    }
    onCanceled: confirmDelete.opened = false
  }

  // Esc anywhere in the card cancels; Ctrl+Enter saves from any field.
  Keys.onEscapePressed: {
    if (confirmDelete.opened) confirmDelete.opened = false
    else root.panel.editing = null
  }
  focus: true

  Shortcut {
    sequences: ["Ctrl+Return", "Ctrl+Enter"]
    onActivated: root.commit()
  }
}
