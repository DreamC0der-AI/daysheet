// Tear off yesterday's sheet once the browser is really drawing the page.
requestAnimationFrame(() => document.documentElement.classList.add("opened"));

// A photo that can't load leaves no gap: the story goes back to text only.
for (const image of document.querySelectorAll(".photo img")) {
  image.addEventListener("error", () => image.closest(".photo").remove(), { once: true });
}
