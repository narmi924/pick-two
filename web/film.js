"use strict";

// The film loads nothing until somebody starts it. Until then one large button covers the picture, afterwards the browser's own controls are there.
{
  const film = el("player"), button = el("roll");
  const label = () => {
    const words = t("Play the film, 2 minutes, English with captions in the picture", "播放影片，2 分钟，英文旁白，画面里有英文字幕");
    button.lastElementChild.textContent = words;
    film.setAttribute("aria-label", t("Film: how Pick Two answers one ticket", "影片：Pick Two 怎样回答一张工单"));
    el("github").alt = t("The issue on GitHub: “How many active bookings do I have, and what time should I have it ready?” Under it is the reply: “You have one active booking for WP-7142: PU-60247, on Monday 28 December 2026 from 13:15 to 15:45. The second confirmation email does not mean a second booking. Have your crate ready by 13:15.”",
      "GitHub 上的工单，客户问 WP-7142 有几个有效预约、几点前要准备好。下面是回复：有一个有效预约 PU-60247，2026 年 12 月 28 日星期一 13:15 到 15:45，第二封确认邮件不代表有第二个预约，请在 13:15 前准备好。");
  };
  const started = () => {
    button.hidden = true;
    film.controls = true;
  };
  film.controls = false;
  button.hidden = false;
  button.onclick = () => {
    started();
    film.focus({preventScroll: true});
    // A browser that refuses still shows its own controls.
    film.play()?.catch(() => {});
  };
  film.addEventListener("play", started);
  label();
  document.addEventListener("translated", label);

  // Somebody who arrives with a link such as #film lands there, although the page above it still grows while its fonts load.
  let moved = false;
  for (const kind of ["wheel", "touchstart", "pointerdown", "keydown"]) addEventListener(kind, () => { moved = true; }, {once: true, passive: true});
  const land = () => {
    const place = /^#[a-z-]+$/.test(location.hash) && document.querySelector(location.hash);
    if (place && !moved) place.scrollIntoView({behavior: "instant"});
  };
  addEventListener("load", land);
  document.fonts?.ready.then(land);
}
