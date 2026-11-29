// BIP landing page: dot glow from the notch, BIP's eyes, the Spicy/Clean switch and entrance triggers.
// No dependencies. Everything degrades to a static page without JS or under prefers-reduced-motion.
(() => {
  const root = document.documentElement;
  root.classList.add("js");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Smooth value noise, enough for slow drifting light.
  const hash = (x, y) => {
    const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
    return s - Math.floor(s);
  };
  const noise = (x, y) => {
    const xi = Math.floor(x), yi = Math.floor(y);
    const xf = x - xi, yf = y - yi;
    const u = xf * xf * (3 - 2 * xf), v = yf * yf * (3 - 2 * yf);
    const a = hash(xi, yi), b = hash(xi + 1, yi), c = hash(xi, yi + 1), d = hash(xi + 1, yi + 1);
    return (a + (b - a) * u) * (1 - v) + (c + (d - c) * u) * v;
  };
  const fbm = (x, y) => 0.6 * noise(x, y) + 0.3 * noise(x * 2.1 + 5.2, y * 2.1 + 1.3) + 0.1 * noise(x * 4.3 + 9.1, y * 4.3 + 7.7);

  // Iridescent rim colours from the BIP mark, blended toward porcelain eye light at the core.
  const porcelain = [255, 241, 224];
  const iris = [[94, 231, 255], [199, 166, 255], [255, 198, 160]];
  const irisAt = (t) => {
    const p = Math.min(1, Math.max(0, t));
    const i = p < 0.5 ? 0 : 1;
    const local = i === 0 ? p * 2 : (p - 0.5) * 2;
    const a = iris[i], b = iris[i + 1];
    return [a[0] + (b[0] - a[0]) * local, a[1] + (b[1] - a[1]) * local, a[2] + (b[2] - a[2]) * local];
  };

  // A dot-matrix glow. `field(nx, ny, t)` returns light 0..1 and a colour mix 0..1 for a dot.
  function dotGlow(stage, dotsCanvas, bloomCanvas, field, { pitch = 6, radius = 1.3, fps = 30, speed = 1 } = {}) {
    const dots = dotsCanvas.getContext("2d");
    const bloom = bloomCanvas.getContext("2d");
    if (!dots || !bloom) return;
    let width = 0, height = 0;

    function size() {
      const rect = stage.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = Math.max(200, Math.round(rect.width));
      height = Math.max(60, Math.round(rect.height));
      dotsCanvas.width = Math.round(width * dpr);
      dotsCanvas.height = Math.round(height * dpr);
      dots.setTransform(dpr, 0, 0, dpr, 0, 0);
      bloomCanvas.width = Math.max(48, Math.round(width / 4));
      bloomCanvas.height = Math.max(16, Math.round(height / 4));
    }

    function draw(t) {
      dots.clearRect(0, 0, width, height);
      bloom.clearRect(0, 0, bloomCanvas.width, bloomCanvas.height);
      const cols = Math.ceil(width / pitch), rows = Math.ceil(height / pitch);
      const bx = bloomCanvas.width / width, by = bloomCanvas.height / height;
      for (let r = 0; r < rows; r++) {
        const y = r * pitch + pitch / 2;
        for (let c = 0; c < cols; c++) {
          const x = c * pitch + pitch / 2;
          const [light, mix] = field(x / width, y / height, t, width, height);
          const alpha = Math.min(1, 0.04 + 0.42 * light + 0.54 * Math.pow(light, 1.6));
          if (alpha < 0.05) continue;
          const tint = irisAt(x / width);
          const k = Math.min(1, Math.max(0, mix));
          const rC = porcelain[0] * (1 - k) + tint[0] * k;
          const gC = porcelain[1] * (1 - k) + tint[1] * k;
          const bC = porcelain[2] * (1 - k) + tint[2] * k;
          dots.fillStyle = `rgba(${rC | 0},${gC | 0},${bC | 0},${alpha.toFixed(3)})`;
          dots.beginPath();
          dots.arc(x, y, radius, 0, Math.PI * 2);
          dots.fill();
          if (light > 0.3) {
            bloom.fillStyle = `rgba(${rC | 0},${gC | 0},${bC | 0},${Math.min(0.6, light * 0.5).toFixed(3)})`;
            bloom.fillRect(x * bx - 1.5, y * by - 1.5, 3, 3);
          }
        }
      }
    }

    size();
    draw(1.5);
    if (reducedMotion) {
      window.addEventListener("resize", () => { size(); draw(1.5); });
      return;
    }
    let frame = 0, visible = true, last = 0;
    const start = performance.now();
    const tick = (now) => {
      if (!visible || document.hidden) { frame = 0; return; }
      if (now - last >= 1000 / fps) { last = now; draw(1.5 + ((now - start) / 1000) * 0.5 * speed); }
      frame = requestAnimationFrame(tick);
    };
    const sync = () => {
      if (visible && !document.hidden) { if (!frame) frame = requestAnimationFrame(tick); }
      else if (frame) { cancelAnimationFrame(frame); frame = 0; }
    };
    new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; sync(); }).observe(stage);
    document.addEventListener("visibilitychange", sync);
    window.addEventListener("resize", () => { size(); draw(1.5); });
    sync();
  }

  // Header: light pours down out of the notch at top centre and drifts in slow curtains.
  const heroStage = document.querySelector(".glow-stage");
  if (heroStage) {
    dotGlow(heroStage, heroStage.querySelector(".glow-dots"), heroStage.querySelector(".glow-bloom"), (nx, ny, t, w) => {
      const aspect = w / 230;
      const dx = (nx - 0.5) * aspect;
      const spread = 0.45 + ny * 1.7;
      const cone = Math.exp(-(dx * dx) / (spread * spread * 1.6));
      const curtains = fbm(nx * 7 + t * 0.18, ny * 1.4 - t * 0.12);
      const shimmer = 0.75 + 0.25 * Math.sin(nx * 22 - t * 1.4 + curtains * 3);
      const ambient = 0.9 * Math.max(0, fbm(nx * 3.2 - t * 0.07, ny * 2 + 3) - 0.4) * (1 - ny);
      const light = Math.min(1, cone * (1 - ny * 0.45) * (0.55 + 1.1 * curtains) * shimmer + ambient);
      const mix = Math.min(1, Math.abs(dx) * 0.9 + ny * 0.5);
      return [light, mix];
    });
  }

  // Training card head: an iridescent band, calmer than the hero.
  const brainStage = document.querySelector(".brain-glow");
  if (brainStage) {
    dotGlow(brainStage, brainStage.querySelector(".brain-dots"), brainStage.querySelector(".brain-bloom"), (nx, ny, t) => {
      const band = fbm(nx * 5 + t * 0.25, ny * 2.2 - t * 0.1);
      const light = Math.max(0, (band - 0.28) * 1.7) * (1 - ny * 0.7);
      return [light, 0.85];
    }, { pitch: 5.5, radius: 1.2, fps: 24 });
  }

  // BIP's eyes: random blinks, and a small glance toward the cursor.
  const notch = document.querySelector(".notch");
  if (notch && !reducedMotion) {
    const blink = () => {
      notch.classList.add("blink");
      setTimeout(() => notch.classList.remove("blink"), 120);
      setTimeout(blink, 3000 + Math.random() * 3000);
    };
    setTimeout(blink, 2200);
    let pending = false;
    window.addEventListener("pointermove", (event) => {
      if (pending || event.pointerType !== "mouse") return;
      pending = true;
      requestAnimationFrame(() => {
        pending = false;
        const rect = notch.getBoundingClientRect();
        const dx = event.clientX - (rect.left + rect.width / 2);
        const dy = event.clientY - (rect.top + rect.height / 2);
        const distance = Math.hypot(dx, dy) || 1;
        notch.style.setProperty("--ex", `${((dx / distance) * Math.min(3, distance / 60)).toFixed(2)}px`);
        notch.style.setProperty("--ey", `${((dy / distance) * Math.min(1.5, distance / 120)).toFixed(2)}px`);
      });
    }, { passive: true });
  }

  // The demo video autoplays muted; under reduced motion it waits for the viewer to press play.
  const demo = document.querySelector(".stage-video");
  if (demo && reducedMotion) {
    demo.removeAttribute("autoplay");
    demo.pause();
  }

  // Spicy / Clean switch swaps BIP's replies in place.
  const voiceCard = document.querySelector(".voice-card");
  if (voiceCard) {
    const buttons = voiceCard.querySelectorAll("[data-tone-set]");
    const lines = voiceCard.querySelectorAll("[data-spicy]");
    buttons.forEach((button) => {
      button.addEventListener("click", () => {
        const tone = button.dataset.toneSet;
        if (voiceCard.dataset.tone === tone) return;
        voiceCard.dataset.tone = tone;
        buttons.forEach((other) => other.setAttribute("aria-pressed", String(other === button)));
        voiceCard.classList.add("swapping");
        setTimeout(() => {
          lines.forEach((line) => { line.textContent = line.dataset[tone]; });
          voiceCard.classList.remove("swapping");
        }, reducedMotion ? 0 : 160);
      });
    });
  }

  // Downloads: the primary button follows the visitor's OS; the other two become the secondary links.
  // The release URLs live once, on the rows in #download. Phones and unknown systems keep the Mac default.
  const systems = {
    mac: { name: "Mac", icon: "#i-apple" },
    windows: { name: "Windows", icon: "#i-windows" },
    linux: { name: "Linux", icon: "#i-linux" },
  };
  const ua = navigator.userAgent;
  const platform = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || "";
  const os = /Android|iPhone|iPad|iPod/i.test(ua) ? "mac"
    : /win/i.test(platform) || /Windows NT/.test(ua) ? "windows"
    : (/linux/i.test(platform) || /Linux|X11|CrOS/.test(ua)) && !/Android/i.test(ua) ? "linux"
    : "mac";
  const fileFor = (key) => document.querySelector(`.dl-row[data-os="${key}"] .pill`);
  if (fileFor(os)) {
    const { name, icon } = systems[os];
    document.querySelectorAll("[data-dl]").forEach((link) => {
      link.href = fileFor(os).href;
      link.querySelector("use").setAttribute("href", icon);
      link.querySelector(".pill-icon").classList.toggle("apple", os === "mac");
      link.querySelector("[data-dl-label]").textContent = `Download for ${name}`;
    });
    document.querySelectorAll("[data-os-name]").forEach((el) => { el.textContent = name; });
    const others = Object.keys(systems).filter((key) => key !== os);
    document.querySelectorAll("[data-alt]").forEach((link, i) => {
      link.href = fileFor(others[i]).href;
      link.textContent = systems[others[i]].name;
    });
    document.querySelectorAll(".dl-row").forEach((row) => {
      const current = row.dataset.os === os;
      row.toggleAttribute("data-current", current);
      row.querySelector(".pill").classList.toggle("light", current);
      row.querySelector(".pill").classList.toggle("dark", !current);
    });
  }

  // Entrances fire once, when a group is a fifth visible.
  const enter = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      entry.target.setAttribute("data-in", "");
      enter.unobserve(entry.target);
    });
  }, { threshold: 0.2 });
  document.querySelectorAll(".stack, .plans").forEach((element) => enter.observe(element));
})();
