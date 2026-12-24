// Tear off yesterday's sheet once the browser is really drawing the page.
requestAnimationFrame(() => document.documentElement.classList.add("opened"));

// A photo that can't load leaves no gap: the story goes back to text only.
for (const image of document.querySelectorAll(".photo img")) {
  image.addEventListener("error", () => image.closest(".photo").remove(), { once: true });
}

const form = document.querySelector("[data-signup]"); // only on the front page

form?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const status = form.querySelector(".status");
  const button = form.querySelector("button");
  const { endpoint } = form.dataset;

  if (!endpoint) {
    status.textContent = "Sign-up isn’t connected yet, so your email wasn’t saved.";
    return;
  }

  button.disabled = true;
  status.textContent = "Sending…";
  try {
    const response = await fetch(endpoint, {
      method: "POST",
      body: new FormData(form),
      headers: { Accept: "application/json" },
    });
    if (!response.ok) throw new Error(`Sign-up failed: ${response.status}`);
    form.reset();
    status.textContent = "You’re on the list. We’ll email you when the app is ready.";
  } catch (error) {
    console.error(error);
    status.textContent = "That didn’t go through. Please try again in a moment.";
  } finally {
    button.disabled = false;
  }
});
