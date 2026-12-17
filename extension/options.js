// Saves the access token where only this extension can read it (not the pages you visit).
const input = document.getElementById("token");
const status = document.getElementById("status");

chrome.storage.local.get("token").then(({ token }) => {
  status.textContent = token ? "A token is saved." : "No token saved yet.";
});

document.getElementById("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const token = input.value.trim();
  if (!/^nm_[A-Za-z0-9_-]{20,97}$/.test(token)) {
    status.textContent = "That doesn't look like a Nookmark token (it starts with nm_).";
    return;
  }
  await chrome.storage.local.set({ token });
  input.value = "";
  status.textContent = "Saved.";
});

document.getElementById("clear").addEventListener("click", async () => {
  await chrome.storage.local.remove("token");
  status.textContent = "Token removed.";
});
