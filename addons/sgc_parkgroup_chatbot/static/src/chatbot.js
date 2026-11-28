// Lazy-loads the pinned n8n chat widget after the page is idle, skipping the website editor.
const N8N_CHAT = 'https://cdn.jsdelivr.net/npm/@n8n/chat@1.41.3/dist';
const WEBHOOK = 'https://n8n.sgctech.ai/webhook/8d5d3e37-32e1-4e76-b92a-63c607e97555/chat';

const HISTORY_KEY = 'sgcParkChatHistory';
const HISTORY_TTL = 6 * 3600 * 1000; // matches the AI's 6-hour thread reset in n8n (Guard Before Agent)
const HISTORY_MAX = 100;

function readHistory(sessionId) {
    try {
        const saved = JSON.parse(localStorage.getItem(HISTORY_KEY));
        if (saved && saved.sessionId === sessionId && Date.now() - saved.ts < HISTORY_TTL) {
            return saved.messages;
        }
    } catch (e) {
        // storage blocked or corrupt: start with an empty chat
    }
    return [];
}

function saveTurn(sessionId, question, answer) {
    try {
        const messages = [...readHistory(sessionId), { human: true, text: question }, { human: false, text: answer }];
        localStorage.setItem(HISTORY_KEY, JSON.stringify({ sessionId, ts: Date.now(), messages: messages.slice(-HISTORY_MAX) }));
    } catch (e) {
        // storage blocked: the chat still works, it just won't survive a reload
    }
}

// ponytail: @n8n/chat restores messages only through this webhook and the n8n trigger returns none,
// so serve them from the browser. Replace with server history if n8n's trigger ever exposes agent memory.
function keepChatHistory() {
    const realFetch = window.fetch;
    window.fetch = async (input, init) => {
        let body = null;
        if (input === WEBHOOK && typeof init?.body === 'string') {
            try {
                body = JSON.parse(init.body);
            } catch (e) {
                // not ours to interpret: pass through
            }
        }
        if (body?.action === 'loadPreviousSession') {
            const data = readHistory(body.sessionId).map((m) => ({
                id: [m.human ? 'HumanMessage' : 'AIMessage'],
                kwargs: { content: m.text },
            }));
            return new Response(JSON.stringify({ data }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        const response = await realFetch(input, init);
        if (body?.action === 'sendMessage' && response.ok) {
            response.clone().json().then((reply) => {
                if (reply?.output) {
                    saveTurn(body.sessionId, body.chatInput, reply.output);
                }
            }).catch(() => {});
        }
        return response;
    };
}

async function boot() {
    if (document.body.classList.contains('editor_enable') || window.self !== window.top) {
        return;
    }
    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = `${N8N_CHAT}/style.css`;
    // Brand overrides must come after the vendor sheet.
    document.head.insertBefore(css, document.head.querySelector('link[href*="sgc_parkgroup_chatbot"]'));
    const { createChat } = await import(`${N8N_CHAT}/chat.bundle.es.js`);
    keepChatHistory();
    createChat({
        webhookUrl: WEBHOOK,
        mode: 'window',
        showWelcomeScreen: false,
        defaultLanguage: 'en',
        initialMessages: [
            'Welcome to PARK Group! 👋',
            'Ask me about our projects, or say "menu" to see what I can help with.',
        ],
        i18n: {
            en: {
                title: 'PARK Group Assistant',
                subtitle: '“Building with Purpose”',
                footer: '',
                getStarted: 'New conversation',
                inputPlaceholder: 'Type your message…',
                closeButtonTooltip: 'Close chat',
            },
        },
    });
    showTeaser();
}

// Floating greeting above the toggle: once per browser session, hides on open/dismiss.
function showTeaser() {
    try {
        if (sessionStorage.getItem('sgcChatTeaser')) {
            return;
        }
        sessionStorage.setItem('sgcChatTeaser', '1');
    } catch (e) {
        // storage blocked: show anyway
    }
    setTimeout(() => {
        const toggle = document.querySelector('.chat-window-toggle');
        if (!toggle || document.querySelector('.chat-window')?.getBoundingClientRect().width) {
            return;
        }
        const teaser = document.createElement('div');
        teaser.className = 'sgc-chat-teaser';
        teaser.setAttribute('role', 'status');
        teaser.innerHTML = '<span>👋 Hi! I’m the PARK Group assistant. Need a hand?</span>' +
            '<button type="button" aria-label="Dismiss greeting">×</button>';
        const close = () => teaser.remove();
        teaser.querySelector('button').addEventListener('click', close);
        toggle.addEventListener('click', close, { once: true });
        document.body.appendChild(teaser);
    }, 4000);
}

if ('requestIdleCallback' in window) {
    requestIdleCallback(boot, { timeout: 3000 });
} else {
    setTimeout(boot, 1500);
}
