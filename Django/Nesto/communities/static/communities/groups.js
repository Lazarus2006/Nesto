(() => {
    const chat = document.getElementById("group-chat-messages");
    const form = document.getElementById("group-chat-form");
    const input = document.getElementById("group-message-input");
    if (!chat || !form || !input) return;

    const sendButton = document.getElementById("group-chat-send");
    const errorBox = document.getElementById("group-chat-error");
    const connectionStatus = document.getElementById("chat-connection-status");
    const currentUser = chat.dataset.currentUser;
    const pollUrl = chat.dataset.pollUrl;
    const initialMessages = Array.from(chat.querySelectorAll("[data-message-id]"));
    let latestId = initialMessages.reduce(
        (latest, element) => Math.max(latest, Number(element.dataset.messageId) || 0),
        0
    );
    let polling = false;

    const formatTime = (value) => {
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return "";
        return new Intl.DateTimeFormat(undefined, {
            hour: "2-digit",
            minute: "2-digit",
        }).format(date);
    };

    const renderMessage = (message) => {
        if (chat.querySelector(`[data-message-id="${message.id}"]`)) return;
        const nearBottom =
            chat.scrollHeight - chat.scrollTop - chat.clientHeight < 100;
        const emptyState = document.getElementById("group-chat-empty");
        if (emptyState) emptyState.remove();

        const article = document.createElement("article");
        article.className = `group-chat-message flex ${
            message.author === currentUser ? "justify-end" : "justify-start"
        }`;
        article.dataset.messageId = String(message.id);

        const bubble = document.createElement("div");
        bubble.className = message.author === currentUser
            ? "max-w-[88%] rounded-2xl rounded-br-md bg-nest-700 px-3.5 py-2.5 text-white shadow-sm sm:max-w-[76%] sm:px-4"
            : "max-w-[88%] rounded-2xl rounded-bl-md border border-line bg-white px-3.5 py-2.5 text-ink shadow-sm sm:max-w-[76%] sm:px-4";

        if (message.author !== currentUser) {
            const author = document.createElement("p");
            author.className = "mb-1 text-xs font-bold text-nest-700";
            author.textContent = message.author;
            bubble.appendChild(author);
        }

        const content = document.createElement("p");
        content.className = "whitespace-pre-wrap break-words text-sm leading-6";
        content.textContent = message.content;
        bubble.appendChild(content);

        const time = document.createElement("time");
        time.className = message.author === currentUser
            ? "mt-1 block text-right text-[10px] text-nest-100"
            : "mt-1 block text-right text-[10px] text-slate-400";
        time.dateTime = message.created_at;
        time.textContent = formatTime(message.created_at);
        bubble.appendChild(time);

        article.appendChild(bubble);
        chat.appendChild(article);
        latestId = Math.max(latestId, Number(message.id) || 0);
        if (nearBottom || message.author === currentUser) {
            chat.scrollTop = chat.scrollHeight;
        }
    };

    const showError = (message) => {
        errorBox.textContent = message;
        errorBox.classList.remove("hidden");
    };

    const setConnectionStatus = (connected) => {
        const indicator = connectionStatus?.querySelector("[data-connection-indicator]");
        const label = connectionStatus?.querySelector("[data-connection-label]");
        if (!indicator || !label) return;
        label.textContent = connected ? "Connected" : "Reconnecting";
        indicator.classList.toggle("bg-nest-600", connected);
        indicator.classList.toggle("bg-amber-500", !connected);
    };

    const pollMessages = async () => {
        if (polling || document.hidden) return;
        polling = true;
        try {
            const response = await fetch(
                `${pollUrl}?after_id=${latestId}`,
                { headers: { Accept: "application/json" }, cache: "no-store" }
            );
            if (!response.ok) throw new Error("Chat temporarily unavailable.");
            const data = await response.json();
            data.messages.forEach(renderMessage);
            setConnectionStatus(true);
        } catch {
            setConnectionStatus(false);
        } finally {
            polling = false;
        }
    };

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!input.value.trim()) return;

        sendButton.disabled = true;
        errorBox.classList.add("hidden");
        try {
            const response = await fetch(form.action, {
                method: "POST",
                headers: {
                    Accept: "application/json",
                    "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                    "X-Requested-With": "XMLHttpRequest",
                },
                body: new URLSearchParams(new FormData(form)),
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || "Could not send message.");
            renderMessage(data.message);
            input.value = "";
            input.focus();
        } catch (error) {
            showError(error.message || "Could not send message. Please try again.");
        } finally {
            sendButton.disabled = false;
        }
    });

    input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            form.requestSubmit();
        }
    });

    chat.scrollTop = chat.scrollHeight;
    pollMessages();
    window.setInterval(pollMessages, 4000);
})();
