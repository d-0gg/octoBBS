/* octoBBS: one selection bar, driven by the keyboard and the mouse.
   The bar takes its colour from the fish in context: the plate on an article,
   or the plate belonging to whichever row is selected. Sampling is local, in a
   canvas, so nothing leaves the machine. */
(() => {
  "use strict";

  const ROWS_PER_JUMP = 8;
  const rows = Array.from(document.querySelectorAll("[data-row]"));
  const scroller = document.querySelector("[data-scroll]");
  const autoSelect = document.querySelector("[data-autoselect]");
  const pageSwatch = document.querySelector("#main[data-swatch]");
  const pageSwatchUrl = pageSwatch ? pageSwatch.getAttribute("data-swatch") : "";
  const active = document.activeElement;
  const inputFocused =
    active instanceof HTMLElement && active.matches("input, textarea, select");
  const hasAutofocus = Boolean(document.querySelector("[autofocus]"));
  const accents = new Map();
  let accentRun = 0;
  let index = rows.findIndex((row) => row.hasAttribute("data-selected"));
  if (index < 0 && autoSelect && rows.length && !inputFocused && !hasAutofocus) {
    index = 0;
  }

  const INK_LUMINANCE = 0.0228;

  function luminance(red, green, blue) {
    const channel = (value) => {
      const c = value / 255;
      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue);
  }

  function contrastOnInk(red, green, blue) {
    return (luminance(red, green, blue) + 0.05) / (INK_LUMINANCE + 0.05);
  }

  function hslToRgb(hue, sat, light) {
    const h = hue / 360;
    const q = light < 0.5 ? light * (1 + sat) : light + sat - light * sat;
    const p = 2 * light - q;
    const channel = (t) => {
      let x = t;
      if (x < 0) x += 1;
      if (x > 1) x -= 1;
      if (x < 1 / 6) return p + (q - p) * 6 * x;
      if (x < 1 / 2) return q;
      if (x < 2 / 3) return p + (q - p) * (2 / 3 - x) * 6;
      return p;
    };
    return [
      Math.round(channel(h + 1 / 3) * 255),
      Math.round(channel(h) * 255),
      Math.round(channel(h - 1 / 3) * 255),
    ];
  }

  /* Hold the sampled colour in a band that keeps dark ink readable on it.
     Saturated blues are dark, so lift lightness until the ink clears 4.5:1. */
  function accentFrom(red, green, blue) {
    const r = red / 255;
    const g = green / 255;
    const b = blue / 255;
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    const delta = max - min;
    const light = (max + min) / 2;
    if (!delta) return "";
    const sat = light > 0.5 ? delta / (2 - max - min) : delta / (max + min);
    if (sat < 0.12) return "";
    let hue;
    if (max === r) {
      hue = ((g - b) / delta + (g < b ? 6 : 0)) / 6;
    } else if (max === g) {
      hue = ((b - r) / delta + 2) / 6;
    } else {
      hue = ((r - g) / delta + 4) / 6;
    }
    const h = Math.round(hue * 360);
    const s = Math.min(0.85, Math.max(0.45, sat));
    let l = Math.min(0.72, Math.max(0.6, light));
    let rgb = hslToRgb(h, s, l);
    while (contrastOnInk(rgb[0], rgb[1], rgb[2]) < 4.6 && l < 0.88) {
      l = Math.min(0.88, l + 0.02);
      rgb = hslToRgb(h, s, l);
    }
    return `hsl(${h} ${Math.round(s * 100)}% ${Math.round(l * 100)}%)`;
  }

  /* Average a 24x24 copy of the plate, weighting saturated midtones so the
     animal's colour wins over water, sand and studio backdrops. */
  function sample(url) {
    if (accents.has(url)) return Promise.resolve(accents.get(url));
    return new Promise((resolve) => {
      const image = new Image();
      image.decoding = "async";
      image.onload = () => {
        let accent = "";
        try {
          const size = 24;
          const canvas = document.createElement("canvas");
          canvas.width = size;
          canvas.height = size;
          const context = canvas.getContext("2d", { willReadFrequently: true });
          context.drawImage(image, 0, 0, size, size);
          const { data } = context.getImageData(0, 0, size, size);
          let reds = 0;
          let greens = 0;
          let blues = 0;
          let weight = 0;
          for (let i = 0; i < data.length; i += 4) {
            if (data[i + 3] < 200) continue;
            const r = data[i];
            const g = data[i + 1];
            const b = data[i + 2];
            const high = Math.max(r, g, b);
            const low = Math.min(r, g, b);
            const mid = (high + low) / 2;
            if (mid < 28 || mid > 240) continue;
            const sat = high === 0 ? 0 : (high - low) / high;
            const w = (0.15 + sat) * (1 - Math.abs(mid - 128) / 168);
            reds += r * w;
            greens += g * w;
            blues += b * w;
            weight += w;
          }
          if (weight > 0) {
            accent = accentFrom(
              Math.round(reds / weight),
              Math.round(greens / weight),
              Math.round(blues / weight)
            );
          }
        } catch (error) {
          accent = "";
        }
        accents.set(url, accent);
        resolve(accent);
      };
      image.onerror = () => {
        accents.set(url, "");
        resolve("");
      };
      image.src = url;
    });
  }

  function shift(row) {
    const url = (row && row.getAttribute("data-swatch")) || pageSwatchUrl;
    const run = (accentRun += 1);
    if (!url) {
      document.documentElement.style.removeProperty("--fish");
      return;
    }
    sample(url).then((accent) => {
      if (run !== accentRun) return;
      const root = document.documentElement;
      if (accent) {
        root.style.setProperty("--fish", accent);
      } else {
        root.style.removeProperty("--fish");
      }
    });
  }

  function paint(next, scroll = true) {
    if (!rows.length) return;
    index = Math.max(0, Math.min(next, rows.length - 1));
    rows.forEach((row, i) => {
      row.classList.toggle("is-sel", i === index);
    });
    shift(rows[index]);
    if (scroll) {
      rows[index].scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }

  function selected() {
    return index >= 0 ? rows[index] : null;
  }

  /* Scroll the glass by most of a screen. Used when the page has no selection
     bar, such as the middle of an article. */
  function scrollPage(direction) {
    if (!scroller) return;
    const step = Math.max(240, Math.round(scroller.clientHeight * 0.82));
    scroller.scrollBy(0, step * direction);
  }

  function goBack() {
    const referrer = document.referrer;
    if (history.length > 1 && referrer && referrer.startsWith(location.origin)) {
      history.back();
    } else {
      location.assign("/");
    }
  }

  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || event.altKey || event.metaKey || event.ctrlKey) {
      return;
    }
    const target = event.target;
    const typing =
      target instanceof HTMLElement &&
      (target.matches("input, textarea, select") || target.isContentEditable);

    if (event.key === "/" && !typing) {
      const input = document.querySelector("[data-search-input]");
      if (input) {
        event.preventDefault();
        input.focus();
        input.select();
      } else {
        event.preventDefault();
        location.assign("/search");
      }
      return;
    }

    if (event.key === "Escape") {
      event.preventDefault();
      if (typing) {
        target.blur();
      }
      goBack();
      return;
    }

    if (typing) {
      if (event.key === "ArrowDown" && rows.length) {
        event.preventDefault();
        target.blur();
        paint(index < 0 ? 0 : index + 1);
      } else if (event.key === "ArrowUp" && rows.length) {
        event.preventDefault();
        target.blur();
        paint(index < 0 ? 0 : index - 1);
      }
      return;
    }

    if (event.key === "ArrowDown") {
      event.preventDefault();
      paint(index + 1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      paint(index <= 0 ? 0 : index - 1);
    } else if (event.key === "Home") {
      event.preventDefault();
      paint(0);
    } else if (event.key === "End") {
      event.preventDefault();
      paint(rows.length - 1);
    } else if (event.key === "PageDown" || event.key === "PageUp" || event.key === " ") {
      event.preventDefault();
      const step = event.key === "PageUp" || event.shiftKey ? -1 : 1;
      if (index >= 0) {
        paint(index + step * ROWS_PER_JUMP);
      } else {
        scrollPage(step);
      }
    } else if (event.key === "Enter") {
      const row = selected();
      if (row) {
        event.preventDefault();
        row.click();
      }
    }
  });

  rows.forEach((row, i) => {
    row.addEventListener("mouseenter", () => paint(i, false));
    row.addEventListener("focus", () => paint(i, false));
  });

  if (index >= 0) {
    paint(index, false);
  } else {
    shift(null);
  }
})();
