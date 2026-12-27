try {
  if (localStorage.getItem("feedback-brief-theme") === "light") {
    document.documentElement.dataset.theme = "light";
  }
} catch {
  // Dark remains the default if browser storage is unavailable.
}
