// Log in and out. The password goes straight to the service worker, which talks to the API;
// it's never stored. Only the session token is kept, where web pages can't read it.
const form = document.getElementById("login");
const signedIn = document.getElementById("signed-in");
const status = document.getElementById("status");

function show(email) {
  form.hidden = Boolean(email);
  signedIn.hidden = !email;
  document.getElementById("who").textContent = email ?? ""; // textContent: never parsed as HTML
}

function say(text, isError = false) {
  status.textContent = text;
  status.className = isError ? "error" : "";
}

chrome.storage.local.get(["token", "email"]).then(({ token, email }) => show(token ? email : null));

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const email = document.getElementById("email").value.trim();
  const password = document.getElementById("password");
  if (!email || !password.value) return say("Enter your email and password.", true);
  say("Logging in…");
  const reply = await chrome.runtime.sendMessage({ type: "login", email, password: password.value });
  password.value = "";
  if (!reply?.ok) return say(reply?.error ?? "Couldn't log in.", true);
  show(reply.email);
  say("You're logged in. Click the Nookmark icon on a reel to start.");
});

document.getElementById("logout").addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "logout" });
  show(null);
  say("Logged out.");
});
