// Elliot-GPT front end. History lives in the page; each request sends the whole
// conversation so the server can format it exactly like the training data.

const $ = (id) => document.getElementById(id);
const state = { elliot: "Elliot", history: [], busy: false };

const MEDIA = { "[photo]": "📷 sent a photo", "[video]": "🎬 sent a video", "[voice message]": "🎤 voice message",
                "[link]": "🔗 sent a link", "[gif]": "GIF", "[sticker]": "sticker" };

async function init() {
  const info = await (await fetch("/api/info")).json();
  state.elliot = info.elliot;
  for (const id of ["elliot-name", "header-name"]) $(id).textContent = info.elliot;
  $("input").placeholder = `Text ${info.elliot}…`;
  $("my-name").value = localStorage.getItem("myName") || info.me;
  $("platform").value = localStorage.getItem("platform") || "imessage";
  $("is-group").checked = localStorage.getItem("isGroup") === "1";
  const labels = { demo: "demo mode · canned replies", untrained: "untrained base model", "fine-tuned": "fine-tuned on real texts" };
  $("mode-badge").textContent = labels[info.mode] || info.mode;
  if (info.facts.length) {
    $("facts-panel").hidden = false;
    $("facts").innerHTML = "";
    for (const f of info.facts) { const li = document.createElement("li"); li.textContent = f; $("facts").append(li); }
  }
}

function addBubble(text, isElliot, sender) {
  const box = $("messages");
  const prev = box.lastElementChild;
  const sameSender = prev && prev.dataset.sender === sender && !prev.classList.contains("typing");
  if (sameSender) prev.classList.remove("last");

  if (!sameSender && !isElliot && $("is-group").checked) {
    const who = document.createElement("div");
    who.className = "who"; who.style.alignSelf = "flex-end"; who.textContent = sender;
    box.append(who);
  }
  const row = document.createElement("div");
  row.className = `row ${isElliot ? "elliot" : "me"} last ${sameSender ? "" : "first"}`;
  row.dataset.sender = sender;
  row.innerHTML = `<div class="avatar-wrap"><img class="avatar" src="/avatar" alt=""></div>`;
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  if (MEDIA[text.trim()]) { bubble.classList.add("media"); bubble.textContent = MEDIA[text.trim()]; }
  else bubble.textContent = text;
  row.append(bubble);
  box.append(row);
  box.scrollTop = box.scrollHeight;
}

function showTyping(on) {
  $("status").textContent = on ? `${state.elliot} is typing…` : "online";
  $("status").classList.toggle("typing", on);
  const existing = document.querySelector(".row.typing");
  if (!on) { existing?.remove(); return; }
  if (existing) return;
  const row = document.createElement("div");
  row.className = "row elliot typing last first";
  row.innerHTML = `<div class="avatar-wrap"><img class="avatar" src="/avatar" alt=""></div>
                   <div class="bubble typing-bubble"><span></span><span></span><span></span></div>`;
  $("messages").append(row);
  $("messages").scrollTop = $("messages").scrollHeight;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function send(text) {
  const me = $("my-name").value.trim() || "Friend";
  state.history.push({ sender: me, text, is_elliot: false });
  addBubble(text, false, me);
  if (!state.busy) respond();      // if he's already typing, he'll get to this after
}

async function respond() {
  state.busy = true;
  await sleep(500);
  try {
    // Keep replying until Elliot has the last word (covers texts sent while he was "typing").
    while (state.history.length && !state.history.at(-1).is_elliot) {
      showTyping(true);
      const res = await fetch("/api/chat", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ history: state.history, platform: $("platform").value, is_group: $("is-group").checked }),
      });
      const { texts } = await res.json();
      if (!texts.length) break;
      for (const [i, t] of texts.entries()) {
        if (i > 0) { showTyping(true); await sleep(Math.min(2500, 350 + 30 * t.length)); }
        showTyping(false);
        state.history.push({ sender: state.elliot, text: t, is_elliot: true });
        addBubble(t, true, state.elliot);
      }
    }
  } catch (e) {
    addBubble("(couldn't reach the model: is the server running?)", true, state.elliot);
  } finally {
    showTyping(false);
    state.busy = false;
  }
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("input").value.trim();
  if (!text) return;
  $("input").value = "";
  send(text);
});
$("new-chat").addEventListener("click", () => { state.history = []; $("messages").innerHTML = ""; $("input").focus(); });
$("my-name").addEventListener("change", () => localStorage.setItem("myName", $("my-name").value));
$("platform").addEventListener("change", () => localStorage.setItem("platform", $("platform").value));
$("is-group").addEventListener("change", () => localStorage.setItem("isGroup", $("is-group").checked ? "1" : "0"));

init();
