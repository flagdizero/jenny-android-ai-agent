---
title: Set it as your launcher
source: docs/start/launcher-setup.md
---

# Set it as your launcher

Jenny can optionally replace your phone's home screen, but you don't have to use it that way — everything else about the app works identically whether or not you do.

## Why this exists

Jenny's manifest declares the `HOME`, `LAUNCHER`, and `DEFAULT` intent categories on its main activity, the same categories a real launcher app declares. That's a deliberate choice, not an accident: the idea is presence. An assistant you have to remember to open is easy to forget about; one that's simply *there* when you press Home is not. If the agent is going to message you proactively and act on a schedule anyway, being the first thing you see reinforces that instead of competing with it.

It is also what makes the "dedicated device" use case work: a spare Android phone, sitting on a desk, permanently plugged in, that boots straight into the agent instead of an app drawer nobody opens.

## Setting it as your launcher

1. Install Jenny (see Install the APK (page start/install)) and complete onboarding.
2. Open the **Settings** page and tap **Home screen**. The row says which app is your home screen now: "another app", or Jenny's name once she is.
3. Android asks whether to use Jenny as your default home app. Say yes.

If Android does not ask — it stops asking after you refuse twice — the same tap opens the system's **Home app** page, where you pick Jenny from the list. On Android 9 and older there is no question at all, and the tap always opens that page.

Pressing Home is not a reliable way in. Since Android 10, a phone that already has a home app goes straight back to it when you press Home, without offering Jenny; only a phone with no home app chosen yet shows a chooser. Jenny never takes the role by herself: it is yours to give, from that row.

## Where the Home button lands

Once Jenny is your launcher, every press of Home arrives inside the app and means "you're home": whatever is open on top closes (a sheet, a mini-app, an enlarged image), you land back in your personal conversation, even if you were inside a notebook, and the chat scrolls to its latest message. The on-screen keyboard closes too; with a physical keyboard the message field keeps the focus, so you can start typing straight away.

There is no setting for where Home lands. Earlier versions had a **Home button** choice (Chat, Apps, Workspace, or "Wherever I was"); it was retired, and Home always goes back to the conversation.

Pressing Back works one layer at a time and, in the personal conversation with nothing open on top, does nothing: since Jenny is the launcher, Back never closes it.

## Jenny and Recents

While Jenny is your launcher she has no card in Recents: Home is how you get back to her. Every time the home screen comes back to the front, Jenny removes any card of her own that Recents still holds.

There were two ways such a card appeared. From Android 14 to 16, tapping one of Jenny's notifications, or the floating mascot, starts a new task beside the home screen; Jenny hands over to the home screen at once, but the empty task could stay behind as a transparent card that led back home. And if you had opened Jenny as a normal app before making her your launcher from Android's settings, that copy stayed in Recents with a second home screen inside. Both were a risk, not a convenience: on Xiaomi, Redmi and Poco phones (HyperOS), **Clear all** closes every app whose card it removes, even one with a service running, so clearing Jenny's card closed Jenny herself, and the home screen reloaded from scratch. Up to 2.1.0 this happened now and then.

On HyperOS a different problem remains, and it is not Jenny's: with any launcher other than Xiaomi's own, tapping a card in Recents sometimes does nothing. The same is reported with other launchers on Redmi and Poco phones, and it doesn't happen with the stock launcher. Opening the app from Jenny's Apps page works.

## Reverting to your normal launcher

Android's Home-app selection is a system setting, not something Jenny controls once you've picked her. To change it back:

1. In Jenny, tap **Settings → Home screen**: while Jenny is your home screen it opens the system's **Home app** page. (From outside Jenny it is Android **Settings → Apps → Default apps → Home app**; the exact path varies a bit by Android version and manufacturer skin.)
2. Select your previous launcher (Nova, the stock launcher, whatever you used before).

Uninstalling Jenny also removes it from the list of launcher candidates automatically, but you don't need to uninstall it just to stop using it as Home — you can keep the app, keep your memory and conversation, and simply launch it like a normal app from your regular home screen instead.

Used that way, Jenny sits in the app switcher like any other app, so swiping through Recents brings you back to it without going through the drawer. (Up to 0.3.0 it didn't: the activity declared `excludeFromRecents`, which earns nothing in launcher mode — the system already keeps the active home task out of Recents — and only ever applied to the case it hurt. Tapping the ongoing notification also brings you back.)

## A note on screen shape

Jenny grew up on a Unihertz Titan 2, a phone with a square 1440×1440 display and a physical keyboard, and the UI still works there: it is built mobile-first and does not assume an aspect ratio. The screenshots in this documentation come from an ordinary tall phone screen (1080×1920), which is what most people will see.

## The honest assessment: as a launcher, it's not a good one

Judged purely as a home-screen replacement, Jenny is a weak launcher. There are no widgets, no folders, no icon packs, and no wallpaper management — none of the things a dedicated launcher app is judged on. What it has instead is a search drawer, the **Apps** page beside the conversation, that lists your installed Android apps alongside Jenny's own mini-apps (see Phone app launcher (page using/app-launcher) for what it can and can't do), plus a theme picker and a mascot.

The launcher role is the *how*, not the *what*: it exists to make the agent the thing you land on, not to compete with Nova or Niagara on features. If you want both — Jenny's presence and a fully-featured launcher — treat this as an either/or per device rather than expecting Jenny to cover both jobs on your primary phone.

## Related pages

- Phone app launcher (page using/app-launcher) — the drawer that opens your apps, and the card (a long press) where you uninstall an Android app or pin a mini-app as a page
- Install the APK (page start/install) — permissions declared, including why there's no `CAMERA` or storage permission
- Introduction (page start/introduction) — the "daily launcher vs. dedicated device" framing in full
