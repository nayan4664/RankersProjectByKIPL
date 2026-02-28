document.addEventListener("DOMContentLoaded", () => {
  /* =========================================================
     BACKEND-DRIVEN DASHBOARD JS (keeps UI/animations)
     ---------------------------------------------------------
     This file now reads values rendered by backend in HTML:
       - #percentText contains overall_percent (e.g. "74.25%")
       - #strong contains strength count (e.g. "5")
       - #focus contains focus count (e.g. "2")
       - #avg contains avg score (e.g. "63.40%")
     Subject cards are rendered by backend with:
       - .subject-percent already set (e.g. "60.00%")
       - .subject-progress-bar has inline width style (e.g. "width: 60.00%")
       - Completed/Pending text already rendered
     We only animate:
       - Count-up numbers (strong/focus/avg)
       - Overall conic circle fill
       - Subject progress bars count-up on scroll (optional; uses current DOM)
  ========================================================= */

  /* ===============================
         HELPERS
  ================================ */

  function parseNumberFromText(text) {
    // Extract first numeric like 74 or 74.25 from "74.25%" or "74%"
    const m = String(text || "").match(/-?\d+(\.\d+)?/);
    return m ? Number(m[0]) : 0;
  }

  function clamp(n, min, max) {
    return Math.max(min, Math.min(max, n));
  }

  function animateValue(id, start, end, duration, suffix = "", decimals = 0) {
    const el = document.getElementById(id);
    if (!el) return;

    const startTime = performance.now();
    const isFloat = decimals > 0;

    function tick(now) {
      const progress = clamp((now - startTime) / duration, 0, 1);
      const value = start + (end - start) * progress;

      const out = isFloat ? value.toFixed(decimals) : Math.round(value).toString();
      el.innerText = out + suffix;

      if (progress < 1) requestAnimationFrame(tick);
    }

    requestAnimationFrame(tick);
  }

  function setOverallCircle(percent) {
    const circle = document.getElementById("circle");
    if (!circle) return;

    const p = clamp(percent, 0, 100);
    const degree = p * 3.6;
    circle.style.background = `conic-gradient(#5bb2e2 ${degree}deg, #e5e7eb ${degree}deg)`;
  }

  /* ===============================
         READ BACKEND VALUES
  ================================ */

  const percentTextEl = document.getElementById("percentText");
  const strongEl = document.getElementById("strong");
  const focusEl = document.getElementById("focus");
  const avgEl = document.getElementById("avg");

  const overallTarget = percentTextEl ? parseNumberFromText(percentTextEl.innerText) : 0;
  const strongTarget = strongEl ? parseNumberFromText(strongEl.innerText) : 0;
  const focusTarget = focusEl ? parseNumberFromText(focusEl.innerText) : 0;
  const avgTarget = avgEl ? parseNumberFromText(avgEl.innerText) : 0;

  // Reset visible text to 0 for animation (UI stays same, just animated)
  if (strongEl) strongEl.innerText = "0";
  if (focusEl) focusEl.innerText = "0";
  if (avgEl) avgEl.innerText = "0%";

  // Animate the counts
  animateValue("strong", 0, strongTarget, 800);
  animateValue("focus", 0, focusTarget, 800);
  // avg can be float; keep 2 decimals if backend provides it
  const avgDecimals = (String(avgTarget).includes(".") ? 2 : 0);
  animateValue("avg", 0, avgTarget, 900, "%", avgDecimals);

  /* ===============================
         OVERALL PROGRESS CIRCLE (ANIMATED)
  ================================ */

  let current = 0;
  const step = overallTarget > 0 ? Math.max(overallTarget / 80, 0.5) : 1; // smooth regardless of target
  const circleInterval = setInterval(() => {
    if (current >= overallTarget) {
      current = overallTarget;
      clearInterval(circleInterval);
    } else {
      current = Math.min(current + step, overallTarget);
    }

    if (percentTextEl) {
      // Match decimals only if overallTarget had decimals
      const decimals = String(overallTarget).includes(".") ? 2 : 0;
      percentTextEl.innerText = Number(current).toFixed(decimals) + "%";
    }
    setOverallCircle(current);
  }, 15);

  /* ===============================
         SUBJECT PROGRESS (ON SCROLL) - OPTIONAL ANIMATION
         (Uses backend-rendered numbers already in DOM)
  ================================ */

  const subjectCards = document.querySelectorAll(".subject-card");
  if (!subjectCards.length) return;

  const observer = new IntersectionObserver(
    (entries, obs) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;

        const card = entry.target;

        // Backend already rendered: percent text like "60.00%"
        const percentEl = card.querySelector(".subject-percent");
        const bar = card.querySelector(".subject-progress-bar");

        const targetPercent = percentEl ? parseNumberFromText(percentEl.innerText) : 0;

        // Start animation from 0 (but keep completed/pending text unchanged)
        if (percentEl) percentEl.innerText = "0%";
        if (bar) bar.style.width = "0%";

        let curr = 0;
        const decimals = String(targetPercent).includes(".") ? 2 : 0;
        const s = targetPercent > 0 ? Math.max(targetPercent / 80, 0.5) : 1;

        const timer = setInterval(() => {
          if (curr >= targetPercent) {
            curr = targetPercent;
            clearInterval(timer);
          } else {
            curr = Math.min(curr + s, targetPercent);
          }

          if (percentEl) percentEl.innerText = Number(curr).toFixed(decimals) + "%";
          if (bar) bar.style.width = curr + "%";
        }, 15);

        obs.unobserve(card);
      });
    },
    { threshold: 0.4 }
  );

  subjectCards.forEach((card) => observer.observe(card));
});
