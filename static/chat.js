(() => {
    "use strict";
    const root = document.getElementById("sduChat");
    if (!root) return;
    const panel = document.getElementById("chatPanel");
    const launcher = document.getElementById("chatLauncher");
    const input = document.getElementById("chatInput");
    const messages = document.getElementById("chatMessages");
    const welcome = document.getElementById("chatWelcome");
    const errorBox = document.getElementById("chatError");
    const sendButton = document.getElementById("chatSend");
    const resetButton = document.getElementById("chatReset");
    const api = root.dataset.api;
    let csrf = "";
    let busy = false;
    let initializing = null;
    let opener = launcher;

    function showError(text) {
        errorBox.textContent = text;
        errorBox.hidden = !text;
    }
    function scrollToEnd() { messages.scrollTop = messages.scrollHeight; }
    function setBusy(value) {
        busy = value;
        sendButton.disabled = value;
        resetButton.disabled = value;
        input.disabled = value;
        root.querySelectorAll("[data-question]").forEach(button => { button.disabled = value; });
    }
    function renderMessage(role, text, sources = [], updated = "") {
        welcome.hidden = true;
        const node = document.createElement("div");
        node.className = `sdu-chat-message ${role === "user" ? "user" : "assistant"}`;
        const label = document.createElement("span");
        label.className = "sdu-chat-message-label";
        label.textContent = role === "user" ? "Вы" : "Помощник SDU";
        const body = document.createElement("div");
        body.className = "sdu-chat-message-text";
        body.textContent = text; // Model/user text is never inserted as HTML.
        node.append(label, body);
        if (sources.length) {
            const list = document.createElement("div");
            list.className = "sdu-chat-sources";
            sources.forEach((source, index) => {
                let url;
                try { url = new URL(source.url); } catch { return; }
                const host = url.hostname;
                if (url.protocol !== "https:" || !(host === "sdu.edu.kz" || host.endsWith(".sdu.edu.kz") || ["drive.google.com", "docs.google.com"].includes(host))) return;
                const link = document.createElement("a");
                link.href = url.href;
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                link.textContent = `${index + 1}. ${source.title}`;
                list.append(link);
            });
            node.append(list);
        }
        if (updated) {
            const date = new Date(updated);
            if (!Number.isNaN(date.getTime())) {
                const note = document.createElement("div");
                note.className = "sdu-chat-source-date";
                note.textContent = `Материалы загружены ${date.toLocaleDateString("ru-RU", {timeZone: "Asia/Almaty"})}`;
                node.append(note);
            }
        }
        messages.append(node);
        scrollToEnd();
        return node;
    }
    async function request(url, options = {}) {
        const response = await fetch(url, {credentials: "same-origin", ...options});
        let data;
        try { data = await response.json(); } catch { throw new Error("Сервис временно недоступен. Попробуйте позже."); }
        if (!response.ok) {
            if (response.status === 403) csrf = "";
            throw new Error(data.error || "Не удалось выполнить запрос.");
        }
        return data;
    }
    async function initialize() {
        if (csrf) return;
        if (initializing) return initializing;
        initializing = (async () => {
            const data = await request(`${api}/session`);
            csrf = data.csrf_token;
            if (!messages.querySelector(".sdu-chat-message")) {
                data.messages.forEach(item => renderMessage(item.role, item.content, item.sources || [], item.updated_at || ""));
            }
        })();
        try { await initializing; } finally { initializing = null; }
    }
    launcher.addEventListener("click", async () => {
        panel.hidden = !panel.hidden;
        launcher.setAttribute("aria-expanded", String(!panel.hidden));
        if (!panel.hidden) {
            opener = document.activeElement instanceof HTMLElement ? document.activeElement : launcher;
            input.focus();
            try { await initialize(); } catch { showError("Не удалось подключиться. Попробуйте отправить вопрос ещё раз."); }
        }
    });
    function close() {
        panel.hidden = true;
        launcher.setAttribute("aria-expanded", "false");
        if (opener.isConnected) opener.focus();
    }
    document.getElementById("chatClose").addEventListener("click", close);
    root.addEventListener("keydown", event => { if (event.key === "Escape" && !panel.hidden) close(); });
    input.addEventListener("input", () => {
        input.style.height = "auto";
        input.style.height = `${Math.min(input.scrollHeight, 100)}px`;
    });
    input.addEventListener("keydown", event => {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            document.getElementById("chatForm").requestSubmit();
        }
    });
    async function send(message) {
        if (busy || !message.trim()) return;
        if (message.length > 2000) { showError("Вопрос должен быть не длиннее 2000 символов."); return; }
        setBusy(true);
        showError("");
        let userNode, typing;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 65000);
        try {
            await initialize();
            userNode = renderMessage("user", message);
            input.value = "";
            input.style.height = "auto";
            typing = document.createElement("div");
            typing.className = "sdu-chat-typing";
            typing.setAttribute("role", "status");
            typing.setAttribute("aria-label", "Ищу ответ в материалах SDU");
            for (let i = 0; i < 3; i++) typing.append(document.createElement("i"));
            messages.append(typing);
            scrollToEnd();
            const data = await request(api, {method: "POST", signal: controller.signal,
                headers: {"Content-Type": "application/json", "X-CSRF-Token": csrf},
                body: JSON.stringify({message})});
            typing.remove();
            renderMessage("assistant", data.answer, data.sources, data.updated_at);
        } catch (error) {
            if (userNode) userNode.remove();
            input.value = message;
            welcome.hidden = Boolean(messages.querySelector(".sdu-chat-message"));
            showError(error.name === "AbortError" ? "Ответ задерживается. Попробуйте снова немного позже." : error.message);
        } finally {
            clearTimeout(timeout);
            if (typing) typing.remove();
            setBusy(false);
            if (!panel.hidden) input.focus();
        }
    }
    document.getElementById("chatForm").addEventListener("submit", event => {
        event.preventDefault();
        send(input.value.trim());
    });
    root.querySelectorAll("[data-question]").forEach(button => {
        button.addEventListener("click", () => send(button.dataset.question));
    });
    resetButton.addEventListener("click", async () => {
        if (busy) return;
        setBusy(true);
        try {
            await initialize();
            await request(`${api}/reset`, {method: "POST", headers: {"X-CSRF-Token": csrf}});
            messages.querySelectorAll(".sdu-chat-message").forEach(node => node.remove());
            welcome.hidden = false;
            showError("");
        } catch (error) { showError(error.message); }
        finally { setBusy(false); input.focus(); }
    });
})();
