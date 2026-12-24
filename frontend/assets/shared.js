// Shared across every page: wallet connection, contract loading, small
// render helpers for the design system (TLP badges, quorum gauge, etc).
// Override in a <script> before shared.js: window.CTI_API_BASE = "https://api.example.com"
const API_BASE = window.CTI_API_BASE || "http://127.0.0.1:5000";

const CTI = (() => {
  let provider, signer, userAddress;
  let contracts = {};

  let chainData = null;

  async function loadChainInfo() {
    try {
      const res = await fetch(`${API_BASE}/api/chain-info`);
      if (!res.ok) {
        console.warn("Contracts not deployed yet — run `npm run deploy:local`.");
        return null;
      }
      chainData = await res.json();
      const runner = signer || provider || null;
      for (const [name, c] of Object.entries(chainData.contracts)) {
        contracts[name] = new ethers.Contract(c.address, c.abi, runner);
      }
      return contracts;
    } catch (e) {
      console.warn("Backend not reachable at", API_BASE, e);
      return null;
    }
  }

  // ---------- wallet ----------
  async function showWalletHelp() {
    if (window.location.protocol === "file:") {
      await showDialog({
        title: "Open over HTTP to use a wallet",
        message: "This page was opened directly from disk (file://). Browser wallets such as MetaMask do not inject into file:// pages, so the site cannot see your wallet.\n\nServe the frontend over HTTP and open it from there:",
        detail: "cd frontend\npython -m http.server 8000\n\nThen open: http://127.0.0.1:8000",
        confirmLabel: "Got it",
      });
      return;
    }
    await showDialog({
      title: "No browser wallet detected",
      message: "No injected wallet was found in this browser. Install MetaMask (or another EVM-compatible wallet), unlock it, and reload this page.",
      detail: "https://metamask.io/download/",
      confirmLabel: "Got it",
    });
  }

  // silent: reconnect to an already-authorized wallet without prompting or
  // toasting (used when navigating between pages).
  async function connectWallet({ silent = false } = {}) {
    if (!window.ethereum) {
      if (!silent) await showWalletHelp();
      return null;
    }
    try {
      provider = new ethers.BrowserProvider(window.ethereum);
      if (silent) {
        const accounts = await provider.send("eth_accounts", []);
        if (!accounts || accounts.length === 0) {
          provider = null;
          return null;
        }
      } else {
        await provider.send("eth_requestAccounts", []);
      }
    } catch (err) {
      console.error("Wallet connection failed", err);
      provider = null;
      if (!silent) {
        const rejected = err && (err.code === 4001 || err.code === "ACTION_REJECTED");
        showToast(
          rejected
            ? "Wallet connection request was rejected."
            : (err && err.message) || "Could not connect to your wallet.",
          "error"
        );
      }
      return null;
    }
    signer = await provider.getSigner();
    userAddress = await signer.getAddress();
    paintWalletButton(userAddress);
    
    // Load and connect smart contracts to the active signer
    if (!chainData || Object.keys(contracts).length === 0) {
      await loadChainInfo();
    } else {
      for (const [name, c] of Object.entries(chainData.contracts)) {
        contracts[name] = new ethers.Contract(c.address, c.abi, signer);
      }
    }

    // Fetch user details for profile dropdown
    try {
      let balance = "0.00";
      if (contracts.CTIToken) {
        const balanceRaw = await contracts.CTIToken.balanceOf(userAddress);
        balance = (Number(balanceRaw) / 1e18).toFixed(2);
      }
      
      const roleRaw = await fetch(`${API_BASE}/api/orgs`);
      let role = "Unknown";
      if (roleRaw.ok) {
        const orgs = await roleRaw.json();
        const me = orgs.find(o => o.wallet_address.toLowerCase() === userAddress.toLowerCase());
        if (me) role = me.role;
      }
      
      updateDropdownMenu(userAddress, role, balance);
      if (!silent) showToast("Wallet connected successfully", "success");
    } catch (e) {
      console.error("Failed to fetch user profile", e);
    }
    
    const network = await provider.getNetwork();
    const badge = document.getElementById("netBadge");
    if (badge) badge.textContent = `chain ${network.chainId}`;

    document.dispatchEvent(new CustomEvent("cti:connected", { detail: { userAddress } }));
    return userAddress;
  }

  function paintWalletButton(addr) {
    const btnText = document.getElementById("connectBtnText");
    if (btnText) {
      btnText.textContent = shortAddr(addr);
    } else {
      const btn = document.getElementById("connectBtn");
      if (btn) btn.textContent = shortAddr(addr);
    }
  }
  
  function updateDropdownMenu(addr, role, balance) {
    const dd = document.getElementById("walletDropdown");
    if (!dd) return;
    document.getElementById("dd-addr").textContent = shortAddr(addr);
    document.getElementById("dd-role").textContent = role;
    document.getElementById("dd-balance").textContent = balance + " CTIT";
  }

  function initHeader() {
    // Proactively load contract metadata on page load
    loadChainInfo();
    // Auto-reconnect if already authorized
    if (window.ethereum) {
      window.ethereum.request({ method: 'eth_accounts' }).then(async (accounts) => {
        if (accounts.length > 0 && !userAddress) {
          await connectWallet({ silent: true });
        }
      }).catch(console.error);
    }

    const btn = document.getElementById("connectBtn");
    const dd = document.getElementById("walletDropdown");
    const setDropdownOpen = (open) => {
      if (!dd) return;
      dd.classList.toggle("hidden", !open);
      if (btn) btn.setAttribute("aria-expanded", String(open));
    };
    if (btn) {
      btn.addEventListener("click", async () => {
        if (!userAddress) {
          await connectWallet();
        } else {
          setDropdownOpen(dd ? dd.classList.contains("hidden") : false);
        }
      });
    }
    
    const disconnectBtn = document.getElementById("disconnectBtn");
    if (disconnectBtn) {
      disconnectBtn.addEventListener("click", () => {
        userAddress = null;
        signer = null;
        provider = null;
        setDropdownOpen(false);
        const btnText = document.getElementById("connectBtnText");
        if (btnText) btnText.textContent = "Connect Wallet";
        showToast("Wallet disconnected", "info");
      });
    }
    
    // Close dropdown on outside click or Escape
    document.addEventListener("click", (e) => {
      const wrap = document.getElementById("walletContainer");
      if (dd && wrap && !wrap.contains(e.target)) {
        setDropdownOpen(false);
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && dd && !dd.classList.contains("hidden")) {
        setDropdownOpen(false);
        btn?.focus();
      }
    });

    // Mobile menu: fades as one surface. aria-expanded / aria-hidden stay in
    // sync so keyboard and screen-reader users get the same state.
    const hamburger = document.getElementById("mobileMenuBtn");
    const mobileMenu = document.getElementById("mobile-menu");
    const mobileClose = document.getElementById("mobileMenuClose");
    const setMenuOpen = (open) => {
      if (!mobileMenu) return;
      mobileMenu.classList.toggle("is-open", open);
      mobileMenu.setAttribute("aria-hidden", String(!open));
      if (hamburger) hamburger.setAttribute("aria-expanded", String(open));
    };
    if (hamburger && mobileMenu) {
      const menuFocusables = () =>
        Array.from(mobileMenu.querySelectorAll('a[href], button:not([disabled])'));
      const closeMenu = (restoreFocus) => {
        setMenuOpen(false);
        if (restoreFocus) hamburger.focus();
      };
      hamburger.addEventListener("click", () => {
        const open = !mobileMenu.classList.contains("is-open");
        setMenuOpen(open);
        if (open) mobileClose?.focus();
      });
      mobileClose?.addEventListener("click", () => closeMenu(true));
      mobileMenu.querySelectorAll("a").forEach((a) => {
        a.addEventListener("click", () => setMenuOpen(false));
      });
      document.addEventListener("keydown", (e) => {
        if (!mobileMenu.classList.contains("is-open")) return;
        if (e.key === "Escape") {
          closeMenu(true);
          return;
        }
        if (e.key !== "Tab") return;
        const focusables = menuFocusables();
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      });
    }

    const updateActiveNav = () => {
      const here = location.pathname.split("/").pop() || "index.html";
      document.querySelectorAll(".nav-link").forEach((a) => {
        const isHere = a.getAttribute("href") === here;
        a.classList.toggle("active", isHere);
        if (isHere) a.setAttribute("aria-current", "page");
        else a.removeAttribute("aria-current");
      });
      document.querySelectorAll("#mobile-menu a[href]").forEach((a) => {
        const isHere = a.getAttribute("href") === here;
        a.classList.toggle("text-amber", isHere);
        a.classList.toggle("text-ink", !isHere);
        if (isHere) a.setAttribute("aria-current", "page");
        else a.removeAttribute("aria-current");
      });
    };
    updateActiveNav();

    // Handle stretch-to-ground animation on scroll inside <main>
    const mainContainer = document.querySelector("main");
    if (mainContainer) {
      mainContainer.addEventListener("scroll", () => {
        if (mainContainer.scrollTop > 18) {
          document.body.classList.add("scrolled");
        } else if (mainContainer.scrollTop <= 2) {
          document.body.classList.remove("scrolled");
        }
      }, { passive: true });
    }

    // Soft navigation between pages so the header, sidebar, and wallet stay mounted
    const ensureScript = (src) => {
      const existing = Array.from(document.scripts).find((s) => s.src === src);
      if (existing) return Promise.resolve();
      return new Promise((resolve, reject) => {
        const s = document.createElement("script");
        s.src = src;
        s.onload = resolve;
        s.onerror = reject;
        document.head.appendChild(s);
      });
    };

    let navToken = 0;
    const navigateTo = async (url, { push = true } = {}) => {
      const token = ++navToken;
      try {
        const res = await fetch(url, { credentials: "same-origin" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const html = await res.text();
        if (token !== navToken) return;

        const doc = new DOMParser().parseFromString(html, "text/html");
        const nextMain = doc.querySelector("main.app-main");
        const currMain = document.querySelector("main.app-main");
        if (!nextMain || !currMain) {
          window.location.href = url;
          return;
        }

        // Load any external head scripts required by the target page (e.g. Chart.js)
        const headScripts = Array.from(doc.head.querySelectorAll("script[src]")).map((s) => s.src);
        await Promise.all(headScripts.map(ensureScript));
        if (token !== navToken) return;

        document.title = doc.title;
        currMain.innerHTML = nextMain.innerHTML;
        currMain.scrollTop = 0;
        document.body.classList.remove("scrolled");

        if (push) history.pushState({ url }, "", url);
        updateActiveNav();
        setMenuOpen(false);

        // Run inline page scripts in an isolated scope so top-level bindings don't collide
        const inlineScripts = Array.from(doc.body.querySelectorAll("script:not([src])"));
        for (const sc of inlineScripts) {
          const runner = document.createElement("script");
          runner.textContent = `(() => {\n${sc.textContent}\n})();`;
          document.body.appendChild(runner);
          runner.remove();
        }
      } catch (err) {
        console.warn("Soft navigation failed, falling back to full load:", err);
        window.location.href = url;
      }
    };

    if (window.location.protocol !== "file:") {
      document.addEventListener("click", (e) => {
        if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        const link = e.target.closest("a[href]");
        if (!link) return;
        if (link.hasAttribute("download") || (link.target && link.target !== "_self")) return;
        const href = link.getAttribute("href");
        if (!href || href.startsWith("#") || href.startsWith("mailto:") || href.startsWith("tel:")) return;

        let targetUrl;
        try {
          targetUrl = new URL(link.href, window.location.href);
        } catch {
          return;
        }
        if (targetUrl.origin !== window.location.origin) return;
        if (!targetUrl.pathname.endsWith(".html") && !targetUrl.pathname.endsWith("/")) return;

        e.preventDefault();
        if (targetUrl.href === window.location.href) {
          setMenuOpen(false);
          return;
        }
        navigateTo(targetUrl.href, { push: true });
      });

      window.addEventListener("popstate", () => {
        navigateTo(window.location.href, { push: false });
      });
    }
    
    // Create toast container if not exists
    if (!document.getElementById("toast-container")) {
      const tc = document.createElement("div");
      tc.id = "toast-container";
      document.body.appendChild(tc);
    }
  }

  // ---------- signed actions (EIP-191 personal_sign) ----------
  // Backend message format: "CTI Network: <action> submission #<id>"
  async function signAction(action, submissionId) {
    if (!signer || !userAddress) {
      throw new Error("Connect your wallet first.");
    }
    const message = `CTI Network: ${action} submission #${submissionId}`;
    const signature = await signer.signMessage(message);
    return { address: userAddress, signature };
  }

  // ---------- formatting helpers ----------
  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  function shortAddr(a) {
    if (!a) return "—";
    return a.slice(0, 6) + "…" + a.slice(-4);
  }

  function timeAgo(iso) {
    const d = new Date(iso);
    const diff = Math.floor((Date.now() - d.getTime()) / 1000);
    if (diff < 60) return `${diff}s ago`;
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    return `${Math.floor(diff / 86400)}d ago`;
  }

  // ---------- TLP badge ----------
  // Real threat-intel sharing convention: TLP:CLEAR (public) vs
  // TLP:AMBER (restricted to a named attribute, here a sector).
  function tlpBadge(encrypted, accessAttribute) {
    if (encrypted) {
      const policy = escapeHtml(accessAttribute || "attribute-gated");
      return `<span class="tlp tlp-amber" title="Restricted to ${policy}">
        <span class="sq" aria-hidden="true"></span>TLP:AMBER</span>`;
    }
    return `<span class="tlp tlp-clear"><span class="sq" aria-hidden="true"></span>TLP:CLEAR</span>`;
  }

  // ---------- status pill ----------
  // Status is spelled out in words (not colour alone), so it still reads
  // correctly in monochrome or to a screen reader.
  function statusPill(status) {
    const map = {
      PENDING: { cls: "status-pending", label: "Pending · awaiting votes" },
      VALIDATED: { cls: "status-validated", label: "Validated · quorum met" },
      REJECTED: { cls: "status-rejected", label: "Rejected · quorum failed" },
    };
    const entry = map[status] || { cls: "status-pending", label: escapeHtml(status || "Pending") };
    return `<span class="status-pill ${entry.cls}">${entry.label}</span>`;
  }

  // ---------- quorum gauge (signature element) ----------
  // Reflects the real on-chain rule in CTIValidation.sol: QUORUM = 3 votes,
  // APPROVAL_THRESHOLD_BPS = 6000 (60%). Segments fill left-to-right as
  // votes land; color reflects whether the running tally is trending
  // toward approval or rejection.
  function quorumGauge(counts, opts = {}) {
    const size = opts.size === "sm" ? "sm" : "";
    const quorum = 3;
    const approve = counts?.approve ?? 0;
    const reject = counts?.reject ?? 0;
    const total = approve + reject;
    const approving = total === 0 || approve / total >= 0.6;

    let segs = "";
    for (let i = 0; i < quorum; i++) {
      if (i < total) {
        segs += `<span class="seg ${approving ? "filled-approve" : "filled-reject"}"></span>`;
      } else {
        segs += `<span class="seg"></span>`;
      }
    }
    const label = counts?.finalized
      ? (approving ? "quorum reached · approved" : "quorum reached · rejected")
      : `${total}/${quorum} votes cast`;
    return `<div class="qgauge ${size}" role="img" aria-label="${label}" title="${label}">${segs}</div>`;
  }

  // ---------- Site dialog (replaces native alert/confirm) ----------
  // Returns a Promise: true when the primary button is chosen, false when
  // cancelled / dismissed. Rendered inside the page with the site's styling.
  function showDialog({
    title = "Notice",
    message = "",
    detail = "",
    confirmLabel = "OK",
    cancelLabel = null,
    danger = false,
  } = {}) {
    return new Promise((resolve) => {
      const existing = document.getElementById("cti-dialog-overlay");
      if (existing) existing.remove();

      const overlay = document.createElement("div");
      overlay.id = "cti-dialog-overlay";
      overlay.className = "cti-dialog-overlay";
      overlay.innerHTML = `
        <div class="cti-dialog" role="dialog" aria-modal="true" aria-labelledby="cti-dialog-title" aria-describedby="cti-dialog-message">
          <h2 id="cti-dialog-title" class="cti-dialog-title"></h2>
          <p id="cti-dialog-message" class="cti-dialog-message"></p>
          <pre id="cti-dialog-detail" class="cti-dialog-detail"></pre>
          <div class="cti-dialog-actions">
            <button type="button" data-dialog="cancel" class="cti-dialog-btn cti-dialog-btn-ghost"></button>
            <button type="button" data-dialog="confirm" class="cti-dialog-btn"></button>
          </div>
        </div>`;

      const dialog = overlay.querySelector(".cti-dialog");
      overlay.querySelector("#cti-dialog-title").textContent = title;
      overlay.querySelector("#cti-dialog-message").textContent = message;

      const detailEl = overlay.querySelector("#cti-dialog-detail");
      if (detail) {
        detailEl.textContent = detail;
      } else {
        detailEl.remove();
      }

      const cancelBtn = overlay.querySelector('[data-dialog="cancel"]');
      if (cancelLabel) {
        cancelBtn.textContent = cancelLabel;
      } else {
        cancelBtn.remove();
      }

      const confirmBtn = overlay.querySelector('[data-dialog="confirm"]');
      confirmBtn.textContent = confirmLabel;
      confirmBtn.classList.add(danger ? "cti-dialog-btn-danger" : "cti-dialog-btn-primary");

      const previouslyFocused = document.activeElement;
      const close = (result) => {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
        if (previouslyFocused && typeof previouslyFocused.focus === "function") {
          previouslyFocused.focus();
        }
        resolve(result);
      };
      const onKey = (e) => {
        if (e.key === "Escape") {
          close(!cancelLabel);
          return;
        }
        if (e.key !== "Tab") return;
        // Keep keyboard focus inside the dialog while it is open.
        const focusables = Array.from(
          dialog.querySelectorAll('button:not([disabled]), [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      };

      confirmBtn.addEventListener("click", () => close(true));
      cancelBtn.addEventListener("click", () => close(false));
      overlay.addEventListener("mousedown", (e) => {
        if (e.target === overlay) close(!cancelLabel);
      });
      document.addEventListener("keydown", onKey);

      document.body.appendChild(overlay);
      setTimeout(() => confirmBtn.focus(), 0);
      // Keep the dialog reference for focus/accessibility tooling.
      dialog.setAttribute("data-ready", "true");
    });
  }

  function confirmDialog(options = {}) {
    return showDialog({ cancelLabel: "Cancel", ...options });
  }

  // ---------- Toast Notification ----------
  // Message text is assigned with textContent, never interpolated as HTML.
  function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    
    const toast = document.createElement("div");
    toast.className = `toast toast-${type}`;
    toast.setAttribute("role", type === "error" ? "alert" : "status");
    
    const iconSvg = (paths) =>
      `<svg class="toast-icon shrink-0" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
    let icon;
    if (type === "success") icon = iconSvg(`<path d="M20 6L9 17l-5-5"/>`);
    else if (type === "error") icon = iconSvg(`<circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/>`);
    else icon = iconSvg(`<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8.5" x2="12.01" y2="8.5"/>`);
    
    toast.innerHTML = icon;
    const text = document.createElement("span");
    text.textContent = String(message);
    toast.appendChild(text);
    container.appendChild(toast);
    
    setTimeout(() => {
      toast.classList.add("fade-out");
      toast.addEventListener("animationend", () => toast.remove());
    }, 4000);
  }

  return {
    connectWallet,
    initHeader,
    loadChainInfo,
    signAction,
    get contracts() { return contracts; },
    get userAddress() { return userAddress; },
    get signer() { return signer; },
    escapeHtml,
    shortAddr,
    timeAgo,
    tlpBadge,
    statusPill,
    quorumGauge,
    showDialog,
    confirmDialog,
    showToast,
  };
})();

document.addEventListener("DOMContentLoaded", CTI.initHeader);
