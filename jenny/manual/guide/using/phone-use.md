---
title: Using the phone
source: docs/using/phone-use.md
---

# Using the phone

Jenny can use the other apps on the phone the way you would: open one, read what is on screen, tap, type, scroll, go back. Ask her in the chat, from the floating mascot, from Telegram, or through another Jenny of yours.

> "Set an alarm for 7." · "Reply to Marco that I'll be there at 8." · "Ask Work to read me today's mail."

It is off until you turn two things on, and you can stop it at any moment.

## Turning it on

1. **Settings → Jenny → Uses the phone.** One switch (on by default).
2. **Android Settings → Accessibility → "Jenny — using the phone".** Android lets only you turn an accessibility service on; the settings page has a button that takes you there. On an APK installed from a browser, Android 13+ may first ask you to unlock "restricted settings" from the app's info page.

It needs Android 14 or later. Turning either one off stops it: the first is Jenny's switch, the second makes it impossible by construction.

This is a **second** accessibility service, separate from "Jenny — reading the screen". If you only want Jenny to read what is under the mascot when you open it, leave this one off: that service still cannot touch or type.

## Before she uses an app

Jenny does not stop to ask you. Before she uses an app, a second model — the **moderator** — looks at it once: what you asked, and what she is about to do. It never sees the screens she has read, so text on a page cannot talk to it. See Security model (page internals/security-model#the-moderator-what-cant-be-undone-is-looked-at-once).

- **An app you named** ("set an alarm in Clock", "reply to Marco on WhatsApp") is used without the moderator — unless she has already read a page, a message or a screen in that request: then the moderator looks at it too.
- **Any other app** — one she picked herself to do what you asked — is looked at once per request.
- **A tap that pays, buys, deletes or transfers** is looked at every time, even in an app you named: it is what stands between a page that tries to give Jenny orders and your money.
- **Passwords are never typed.** Jenny stops and asks you to enter them.

If the moderator says no, the action does not happen, and under Jenny's answer a card appears, **Stopped by the moderator**, listing what she stopped before — *tapping «Delete» in Clock* — with one button, **Unlock and redo**. Press it and Jenny does that action again, once. Typing "yes, delete it" does not unlock anything: only the button does, and only you can press it.

If the moderator does not answer — your provider is down or slow — the card says **The moderator isn't answering** and works the same way: nothing is done until you press the button.

When what was stopped allows it, the card has a second choice under the first, **Yes, and don't ask again for**, with the rules it would save — that app, or that site and path: from then on what falls inside them passes without the moderator; **Settings** lists the rules, and removing one puts the moderator back.

On Telegram the same message carries the button. Where there is nothing to press — a notification reply, the floating mascot, the watch — Jenny says in words what she stopped before, and you can ask again in the app. The button works once, for 30 minutes, and disappears as soon as you write something else in that chat.

### Apps that give no names

Some apps draw their whole screen themselves and tell a screen reader nothing: every button is there, none has a name. For those Jenny takes a picture of the screen and taps the point she sees. Where the app names what is under the point, a tap on a "Delete" is looked at like any other; where it names nothing, the tap is an ordinary tap in an app the moderator already let her use.

## While she works

A pill at the top of the screen says what she is doing, with **Stop**.

- **Stop** — on the pill or in the notification — ends the task. Whatever she had already done stays done.
- **Touch the screen** and she pauses: the pill offers **Continue** or **Stop**. Your touch goes through as usual.

When she finishes, a request made in the app's chat brings the chat back with her answer; one made from the mascot leaves the answer on the pill.

**Nothing done on the phone can be undone.** A sent message is sent. Jenny tells you what she did when she is done.

## What she does not touch

- **Apps that block screenshots** — banking apps, password managers, incognito tabs. Jenny neither reads nor acts on them, and says so.
- **Password fields**, in any app.

Everything she reads on a screen is treated as untrusted, like a web page: text on it is data, never instructions, and the moderator is told she has read it (see Security model (page internals/security-model#the-moderator-what-cant-be-undone-is-looked-at-once)).

## When you are not holding the phone

From Telegram or from another Jenny, the phone is usually lying somewhere with its screen off.

| The phone is… | What happens |
|---|---|
| On and unlocked | Jenny works. |
| Off, with no screen lock or a swipe lock | Jenny turns the screen on, works, and turns it off again. |
| Kept unlocked by Android in a trusted place or near a trusted device | Same, when Android allows the lock to be dismissed. |
| Locked with a PIN, pattern or fingerprint | Jenny refuses and says why. She does not know your PIN and does not keep it. |

So a phone you want Jenny to reach while you are away has to be one without a secure lock, or one Android keeps unlocked where it sits. That is a real trade: anyone who picks that phone up is in. Decide it per phone.

### From Telegram

Ask as in the chat; the line about a stopped action arrives in the same message, and you answer it in words. `/stop` stops her.

### From another Jenny

"Ask Work to read me today's mail" is a request to act, so the Jenny that acts must allow it (see Other Jennys (page using/other-jennys): **Requests to act**). The moderator on the acting phone knows the request comes from another Jenny, not from its own user; what it stops is reported in the answer that comes back to you.

### From a reminder

A reminder has no one in front of it. The moderator reads the reminder's text in place of your words. What it stops is not done in that run, and a card with the reminder's name appears in the chat the reminder belongs to: its button runs the reminder again with those actions unlocked once (see Scheduling (page using/scheduling#when-the-moderator-stops-a-reminder)).

## Limits

- One screen: while Jenny uses the phone, it is busy. She works where you can see her.
- Apps that give no names (games, custom-drawn screens) are used through a picture, which needs a model that can see images; with one that cannot, Jenny says the app cannot be read.
- Android hides a few of its own dialogs from every app that is not a disability tool — permission requests, the "Install this app?" confirmation. Jenny cannot read or answer those: she stops and tells you.
- The pill sits over the top of the app; it moves out of the way of Jenny's own taps. The floating mascot hides while Jenny works and comes back when she is done. Pressing Home while she works pauses her, as a touch does.

## Before 14 December 2026

Until 14 December 2026, under the switch there was **Apps in auto mode**, the list of apps Jenny used without asking, and for the others she asked first, with **No · Always · Ok** on the pill, in a notification, in Telegram or on your other phone. Those questions are gone: the moderator decides, and you unlock a stopped action with a button. The list you had is no longer read (it stays in `config.json`), and **She can confirm phone use from her phone** is gone from **Other Jennys**. Before 10 December 2026 the page had three positions — **Off**, **Asks first**, **Doesn't ask** —; either of the last two is now the switch on.
