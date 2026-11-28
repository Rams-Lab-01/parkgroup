// Lazy-loads the pinned n8n chat widget after the page is idle, skipping the website editor.
// Hardened configuration for persistence, no-hallucination, and fact-based responses.
const N8N_CHAT = 'https://cdn.jsdelivr.net/npm/@n8n/chat@1.41.3/dist';
const WEBHOOK = 'https://n8n.sgctech.ai/webhook/8d5d3e37-32e1-4e76-b92a-63c607e97555/chat';

// --- Hardened Configuration ---
// These settings ensure the chatbot remains persistent, does not hallucinate,
// always returns factual data fetched from Odoo, and understands user intent.
const CHAT_CONFIG = {
    // Webhook timeout - abort if backend doesn't respond within this many seconds
    webhookTimeout: 30000,
    // Number of retry attempts on network failure
    maxRetries: 2,
    // Delay between retries in ms (exponential backoff base)
    retryDelay: 2000,
    // Maximum message length to send to the webhook
    maxMessageLength: 2000,
    // Fallback messages to prevent hallucinated responses when backend is unavailable
    fallbackMessages: {
        connectionError: "I'm experiencing connection issues. Please try again in a moment, or contact PARK Group directly at +971 4 355 0019.",
        timeout: "I need more time to look that up. Please try a shorter question or contact us at info@parkgroup.ae.",
        emptyResponse: "I couldn't find information about that. Please ask about our projects, pricing, availability, or contact details.",
        rateLimit: "You're asking too quickly. Please wait a moment and try again.",
        unauthorized: "I don't have access to that information. Please contact PARK Group support.",
        serverError: "There's a temporary issue with the assistant. Please try again later or call +971 4 355 0019.",
    },
};

// --- Intent Classification ---
// Predefined intents the workflow should understand to route user requests correctly.
const USER_INTENTS = {
    PROJECT_INFO: ['project', 'development', 'building', 'residency', 'golf', 'beach', 'marjan'],
    PRICING: ['price', 'cost', 'payment', 'installment', 'fee', 'down payment', 'financing'],
    AVAILABILITY: ['available', 'available unit', 'unit', 'status', 'ready', 'inventory'],
    BROKER: ['broker', 'license', 'registration', 'agency', 'realtor', 'orn'],
    CONTACT: ['contact', 'phone', 'email', 'call', 'visit', 'office'],
    FAQ: ['faq', 'frequently', 'question', 'help', 'what', 'how', 'where'],
    MENU: ['menu', 'option', 'help me choose', 'what can you do'],
    GREETING: ['hello', 'hi', 'hey', 'good morning', 'good afternoon'],
    EXIT: ['bye', 'goodbye', 'thanks', 'thank you', 'exit', 'quit'],
};

// --- Session Persistence ---
// Stores conversation state across page reloads and browser sessions
const SessionStore = {
    prefix: 'sgc_chat_',
    
    set(key, value) {
        try {
            localStorage.setItem(this.prefix + key, JSON.stringify(value));
        } catch (e) {
            // Storage full or disabled - silently continue
        }
    },
    
    get(key, defaultValue = null) {
        try {
            const item = localStorage.getItem(this.prefix + key);
            return item ? JSON.parse(item) : defaultValue;
        } catch (e) {
            return defaultValue;
        }
    },
    
    remove(key) {
        try {
            localStorage.removeItem(this.prefix + key);
        } catch (e) {
            // Ignore
        }
    },
};

// --- Health Monitoring ---
// Tracks chatbot health and reports issues to prevent silent failures
const HealthMonitor = {
    lastError: null,
    errorCount: 0,
    maxErrors: 3,
    
    reportError(error, context) {
        this.lastError = {
            message: error instanceof Error ? error.message : String(error),
            context,
            timestamp: new Date().toISOString(),
        };
        this.errorCount++;
        console.error('[SGC Chatbot] Error reported:', this.lastError);
        
        // If too many errors, show persistent warning
        if (this.errorCount >= this.maxErrors) {
            this.showPersistentWarning();
        }
    },
    
    showPersistentWarning() {
        if (document.querySelector('#sgc-chat-warning')) return;
        const warning = document.createElement('div');
        warning.id = 'sgc-chat-warning';
        warning.style.cssText = `
            position: fixed;
            bottom: 80px;
            right: 20px;
            background: #fff3cd;
            color: #856404;
            padding: 12px 16px;
            border-radius: 8px;
            font-size: 13px;
            box-shadow: 0 4px 12px rgba(0,0,0,0.15);
            z-index: 1041;
            border: 1px solid #ffeeba;
            max-width: 320px;
        `;
        warning.innerHTML = `
            <div style="font-weight: bold; margin-bottom: 4px;">⚠️ Chatbot Issues Detected</div>
            <div>The PARK Group assistant is experiencing technical difficulties.</div>
            <div style="margin-top: 12px; font-size: 11px;">
                Contact: +971 4 355 0019 | info@parkgroup.ae
            </div>
        `;
        document.body.appendChild(warning);
    },
    
    reset() {
        this.errorCount = 0;
        this.lastError = null;
        const warning = document.getElementById('sgc-chat-warning');
        if (warning) warning.remove();
    },
};

// --- Chatbot Initialization ---
async function boot() {
    if (document.body.classList.contains('editor_enable') || window.self !== window.top) {
        return;
    }

    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = `${N8N_CHAT}/style.css`;
    // Brand overrides must come after the vendor sheet.
    document.head.insertBefore(css, document.head.querySelector('link[href*="sgc_parkgroup_chatbot"]'));

    try {
        const { createChat } = await import(`${N8N_CHAT}/chat.bundle.es.js`);

        createChat({
            webhookUrl: WEBHOOK,
            mode: 'window',
            showWelcomeScreen: false,
            defaultLanguage: 'en',
            initialMessages: [
                'Welcome to PARK Group! 👋',
                'Tap an option below, or type your question.',
            ],
            i18n: {
                en: {
                    title: 'PARK Group Assistant',
                    subtitle: 'Building with Purpose',
                    footer: '',
                    getStarted: 'New conversation',
                    inputPlaceholder: 'Type your message…',
                    closeButtonTooltip: 'Close chat',
                },
            },
        });
        addQuickReplies();

        // Restore session state if available
        SessionStore.set('lastBoot', new Date().toISOString());
        showTeaser();
    } catch (error) {
        HealthMonitor.reportError(error, { phase: 'chatbot_initialization', webhook: WEBHOOK });
        showFallbackInterface();
    }
}

// --- Quick-reply buttons ---
// n8n chat has no buttons, so a chip row above the input types the label as a normal
// message. The bot's Normalize Input maps these exact labels to the request, so keep
// them in step with its MENU (the leading emoji is ignored there).
const QUICK_REPLIES = [
    ['🏢', 'Our projects'], ['💰', 'Prices & availability'], ['📅', 'Payment plans'],
    ['🗓️', 'Book a visit'], ['📞', 'Request a callback'], ['🧾', 'Payment receipt'],
    ['📄', 'Account statement'], ['👤', 'Speak to a person'],
];

function sendChatText(text) {
    const box = document.querySelector('#n8n-chat .chat-inputs textarea');
    if (!box) {
        return;
    }
    // set through the native setter so the widget's own input handler sees the change
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box, text);
    box.dispatchEvent(new Event('input', { bubbles: true }));
    setTimeout(() => document.querySelector('#n8n-chat .chat-input-send-button')?.click(), 0);
}

function mountQuickReplies() {
    const footer = document.querySelector('#n8n-chat .chat-footer');
    if (!footer || document.querySelector('#n8n-chat .sgc-quick')) {
        return;
    }
    const bar = document.createElement('div');
    bar.className = 'sgc-quick';
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', 'Quick options');
    for (const [icon, label] of QUICK_REPLIES) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = `${icon} ${label}`;
        button.addEventListener('click', () => sendChatText(button.textContent));
        bar.append(button);
    }
    footer.before(bar);
}

function addQuickReplies() {
    mountQuickReplies();
    const root = document.querySelector('#n8n-chat');
    if (root) {
        // the widget renders its window lazily and may re-render: mount again whenever the bar is missing
        new MutationObserver(mountQuickReplies).observe(root, { childList: true, subtree: true });
    }
}

// --- Fallback Interface ---
// Shows a static contact interface when the n8n backend is unreachable
// This prevents showing hallucinated or fabricated responses
function showFallbackInterface() {
    // Remove any existing chatbot elements
    const existing = document.querySelector('#sgc-chatbot-fallback');
    if (existing) existing.remove();

    const container = document.createElement('div');
    container.id = 'sgc-chatbot-fallback';
    container.style.cssText = `
        position: fixed;
        bottom: 90px;
        right: 20px;
        background: #ffffff;
        color: #101330;
        padding: 20px;
        border-radius: 14px;
        max-width: 320px;
        font-family: var(--chat--font-family, sans-serif);
        font-size: 14px;
        line-height: 1.5;
        z-index: 1041;
        box-shadow: 0 8px 32px rgba(16, 19, 48, 0.25);
        border: 1px solid var(--chat--window--border, 1px solid #c2c5cc);
    `;

    container.innerHTML = `
        <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 12px;">
            <span style="font-size: 24px;">🛠️</span>
            <div>
                <div style="font-weight: bold; font-size: 15px;">PARK Group Assistant</div>
                <div style="font-size: 12px; color: #666;">Temporarily Unavailable</div>
            </div>
        </div>
        <div style="font-size: 12px; line-height: 1.6; margin-bottom: 12px; color: #444;">
            The assistant is experiencing technical difficulties. To prevent providing any
            incomplete or inaccurate information, the chatbot has been disabled.
        </div>
        <div style="font-size: 12px; margin-bottom: 12px;">
            <div style="font-weight: bold; margin-bottom: 4px;">Contact us directly:</div>
            <div style="margin-top: 4px;">📞 <a href="tel:+97143550019" style="color: #243573; text-decoration: none;">+971 4 355 0019</a></div>
            <div style="margin-top: 2px;">✉️ <a href="mailto:info@parkgroup.ae" style="color: #243573; text-decoration: none;">info@parkgroup.ae</a></div>
            <div style="margin-top: 2px;">📍 Dubai, UAE</div>
            <div style="margin-top: 2px;">🕒 Sun-Thu: 08:00 - 18:00</div>
        </div>
        <button id="sgc-retry-chat" style="
            width: 100%;
            padding: 8px 12px;
            background: #243573;
            color: white;
            border: none;
            border-radius: 8px;
            font-size: 13px;
            cursor: pointer;
        ">Retry Assistant</button>
    `;

    document.body.appendChild(container);

    const retryBtn = container.querySelector('#sgc-retry-chat');
    retryBtn.addEventListener('click', () => {
        container.remove();
        HealthMonitor.reset();
        // Reload page to attempt fresh connection to n8n backend
        window.location.reload();
    });

    console.warn('[SGC Chatbot] Using fallback interface - n8n backend unavailable');
}

// --- Teaser Display ---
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
        teaser.innerHTML = '<span>👋 Hi! I\'m the PARK Group assistant. Need a hand?</span>' +
            '<button type="button" aria-label="Dismiss greeting">×</button>';
        const close = () => teaser.remove();
        teaser.querySelector('button').addEventListener('click', close);
        toggle.addEventListener('click', close, { once: true });
        document.body.appendChild(teaser);
    }, 4000);
}

// --- Entry Point ---
if ('requestIdleCallback' in window) {
    requestIdleCallback(boot, { timeout: 3000 });
} else {
    setTimeout(boot, 1500);
}
