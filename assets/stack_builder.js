(function () {
  "use strict";

  function round1(n) {
    return Math.round(n * 10) / 10;
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initCatalogAndStackBuilder() {
    var dataEl = document.getElementById("catalog-stack-data");
    if (!dataEl) return;

    var payload = JSON.parse(dataEl.textContent);
    var tools = payload.tools || [];
    var providers = payload.providers || [];
    var toolBySlug = {};
    tools.forEach(function (t) { toolBySlug[t.slug] = t; });

    var searchInput = document.getElementById("catalog-search");
    var catButtons = document.querySelectorAll(".pill-btn[data-cat]");
    var cards = document.querySelectorAll(".tool-card[data-slug]");
    var stackCheckboxes = document.querySelectorAll(".stack-checkbox[data-slug]");
    var stackUsersSelect = document.getElementById("stack-users");
    var stackOutEl = document.getElementById("stack-summary-output");

    var activeCat = "all";

    function filterCards() {
      var q = (searchInput ? searchInput.value : "").trim().toLowerCase();
      cards.forEach(function (card) {
        var cat = card.getAttribute("data-category") || "";
        var text = (card.getAttribute("data-search") || "").toLowerCase();
        var catOk = activeCat === "all" || cat === activeCat;
        var qOk = !q || text.indexOf(q) !== -1;
        card.style.display = catOk && qOk ? "" : "none";
      });
    }

    if (searchInput) {
      searchInput.addEventListener("input", filterCards);
    }

    catButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        activeCat = btn.getAttribute("data-cat") || "all";
        catButtons.forEach(function (b) { b.classList.toggle("active", b === btn); });
        filterCards();
      });
    });

    function matchSingleServer(totalRam, totalVcpu, maxVram) {
      var cat = maxVram > 0 ? "gpu" : "vps";
      var matches = [];
      providers.forEach(function (prov) {
        if (prov.category !== cat) return;
        (prov.plans || []).forEach(function (plan) {
          var ok = maxVram > 0
            ? plan.vram_gb >= maxVram && plan.ram_gb >= Math.min(totalRam, 48)
            : plan.ram_gb >= totalRam && plan.vcpu >= Math.min(totalVcpu, 8);
          if (ok) matches.push({ provider: prov, plan: plan });
        });
      });
      if (matches.length === 0) {
        providers.forEach(function (prov) {
          if (prov.category !== cat) return;
          var largest = (prov.plans || []).slice().sort(function (a, b) { return b.ram_gb - a.ram_gb; })[0];
          if (largest) matches.push({ provider: prov, plan: largest });
        });
      }
      matches.sort(function (a, b) { return a.plan.monthly_usd - b.plan.monthly_usd; });
      return matches[0] || null;
    }

    function updateStackSummary() {
      if (!stackOutEl) return;
      var selected = [];
      stackCheckboxes.forEach(function (cb) {
        if (cb.checked) {
          var t = toolBySlug[cb.getAttribute("data-slug")];
          if (t) selected.push(t);
        }
      });

      if (selected.length === 0) {
        stackOutEl.innerHTML =
          '<p style="margin:0;color:var(--ink-muted)">Select 1 or more tools using the <strong>Add to Stack</strong> checkboxes below to size a co-located server (automatically deduplicating shared OS headroom).</p>';
        return;
      }

      var users = Number(stackUsersSelect ? stackUsersSelect.value : 10);
      var extraBlocks = Math.max(0, (users - 10) / 10);

      var sumAppRam = 0;
      var maxOsHeadroom = 0;
      var sumDisk = 0;
      var maxVcpu = 0;
      var extraVcpu = 0;
      var maxVram = 0;

      selected.forEach(function (t) {
        var hp = t.hardware_profile;
        var osHead = (hp.memory_breakdown_gb && hp.memory_breakdown_gb.os_headroom) || 0.4;
        maxOsHeadroom = Math.max(maxOsHeadroom, osHead);
        var toolNetRam = Math.max(0.2, hp.base_ram_gb - osHead) + extraBlocks * hp.per_10_users_ram_gb;
        sumAppRam += toolNetRam;
        sumDisk += hp.base_disk_gb;
        maxVcpu = Math.max(maxVcpu, hp.base_vcpu);
        extraVcpu += Math.max(0, hp.base_vcpu - 1) * 0.5;
        if (hp.requires_gpu) {
          maxVram = Math.max(maxVram, (hp.gpu_vram_tiers && hp.gpu_vram_tiers["7b_q4"]) || 6);
        }
      });

      var totalRam = round1(sumAppRam + maxOsHeadroom);
      var totalVcpu = Math.max(maxVcpu, Math.ceil(maxVcpu + extraVcpu * 0.5));
      var best = matchSingleServer(totalRam, totalVcpu, maxVram);

      var chips = selected.map(function (t) {
        return '<span class="badge badge-accent">' + escapeHtml(t.slug) + '</span>';
      }).join(" ");

      var recHtml = "";
      if (best) {
        var url = best.provider.affiliate_url || best.provider.clean_url;
        var rel = best.provider.affiliate_url ? "sponsored nofollow noopener" : "noopener";
        recHtml =
          '<div class="plan-row" style="margin-top:12px">' +
            '<div class="plan-info">' +
              '<strong>Cheapest Co-Located Match: ' + escapeHtml(best.plan.name) + '</strong>' +
              '<span>' + best.plan.vcpu + ' vCPU · ' + best.plan.ram_gb + 'GB RAM · ' + (best.plan.vram_gb > 0 ? best.plan.vram_gb + 'GB VRAM · ' : '') + best.plan.nvme_gb + 'GB NVMe</span>' +
            '</div>' +
            '<div class="plan-price">' +
              '<span class="price-tag tabular">$' + best.plan.monthly_usd.toFixed(2) + '/mo</span>' +
              '<a class="btn btn-primary" href="' + escapeHtml(url) + '" target="_blank" rel="' + rel + '">Open Vendor</a>' +
            '</div>' +
          '</div>';
      }

      stackOutEl.innerHTML =
        '<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">' +
          '<div><strong>Selected Stack (' + selected.length + '):</strong> ' + chips + '</div>' +
          '<button type="button" class="btn btn-secondary" id="btn-clear-stack">Clear Stack</button>' +
        '</div>' +
        '<div class="kpi-grid" style="grid-template-columns:repeat(auto-fit,minmax(140px,1fr));margin-top:12px;margin-bottom:0">' +
          '<div class="kpi-box"><div class="kpi-label">Combined RAM</div><div class="kpi-val tabular">' + totalRam.toFixed(1) + ' GB</div></div>' +
          '<div class="kpi-box"><div class="kpi-label">Recommended CPU</div><div class="kpi-val tabular">' + totalVcpu + ' vCPU</div></div>' +
          '<div class="kpi-box"><div class="kpi-label">NVMe Storage</div><div class="kpi-val tabular">' + sumDisk + ' GB</div></div>' +
          '<div class="kpi-box"><div class="kpi-label">GPU VRAM Floor</div><div class="kpi-val tabular">' + (maxVram > 0 ? maxVram + ' GB' : 'Optional') + '</div></div>' +
        '</div>' +
        recHtml;

      var clr = document.getElementById("btn-clear-stack");
      if (clr) {
        clr.addEventListener("click", function () {
          stackCheckboxes.forEach(function (c) { c.checked = false; });
          updateStackSummary();
        });
      }
    }

    stackCheckboxes.forEach(function (cb) {
      cb.addEventListener("change", updateStackSummary);
    });
    if (stackUsersSelect) {
      stackUsersSelect.addEventListener("change", updateStackSummary);
    }

    filterCards();
    updateStackSummary();
  }

  document.addEventListener("DOMContentLoaded", initCatalogAndStackBuilder);
})();
