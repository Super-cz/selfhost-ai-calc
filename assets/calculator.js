(function () {
  "use strict";

  function round1(n) {
    return Math.round(n * 10) / 10;
  }

  function round2(n) {
    return Math.round(n * 100) / 100;
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initThemeToggle() {
    var root = document.documentElement;
    var saved = localStorage.getItem("selfhostcalc-theme");
    if (saved === "dark" || saved === "light") {
      root.setAttribute("data-theme", saved);
    }
    var btn = document.getElementById("theme-toggle");
    if (!btn) return;

    function syncLabel() {
      var cur = root.getAttribute("data-theme") === "dark" ? "dark" : "light";
      btn.textContent = cur === "dark" ? "Light Mode" : "Dark Mode";
      btn.setAttribute("aria-pressed", cur === "dark" ? "true" : "false");
    }
    syncLabel();

    btn.addEventListener("click", function () {
      var cur = root.getAttribute("data-theme") === "dark" ? "dark" : "light";
      var next = cur === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      localStorage.setItem("selfhostcalc-theme", next);
      syncLabel();
    });
  }

  function bindCopyButton(btn, getTextFn, defaultLabel) {
    if (!btn) return;
    btn.addEventListener("click", function () {
      var text = getTextFn();
      if (!navigator.clipboard) {
        var ta = document.createElement("textarea");
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
        btn.textContent = "Copied";
        setTimeout(function () { btn.textContent = defaultLabel; }, 1600);
        return;
      }
      navigator.clipboard.writeText(text).then(function () {
        btn.textContent = "Copied";
        setTimeout(function () { btn.textContent = defaultLabel; }, 1600);
      });
    });
  }

  function buildConfiguredCompose(baseYaml, defaultPort, customPort, addLimits, ramGb, addCaddy, serviceName) {
    var out = baseYaml.trim();
    if (customPort && defaultPort && Number(customPort) !== Number(defaultPort)) {
      var escapedPort = String(defaultPort).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      var portRegex = new RegExp("([\"']?)(127\\.0\\.0\\.1:)?" + escapedPort + ":" + escapedPort + "([\"']?)", "g");
      out = out.replace(portRegex, function (_, q1, localBind, q2) {
        return q1 + (localBind || "") + String(customPort) + ":" + String(defaultPort) + q2;
      });
    }

    if (addLimits && ramGb > 0) {
      var memMb = Math.max(512, Math.round(ramGb * 0.85 * 1024));
      var lines = out.split("\n");
      var injected = false;
      var svcHeader = "  " + (serviceName || "app") + ":";
      var outLines = [];
      for (var i = 0; i < lines.length; i++) {
        outLines.push(lines[i]);
        if (!injected && lines[i].indexOf(svcHeader) === 0) {
          outLines.push("    mem_limit: " + memMb + "m");
          injected = true;
        }
      }
      if (!injected) {
        outLines.push("    # Recommended memory cap: " + memMb + "m");
      }
      out = outLines.join("\n");
    }

    if (addCaddy) {
      var targetPort = Number(customPort) || Number(defaultPort) || 8080;
      var caddyBlock =
        "  caddy:\n" +
        "    image: caddy:2-alpine\n" +
        "    restart: unless-stopped\n" +
        "    ports:\n" +
        "      - \"80:80\"\n" +
        "      - \"443:443\"\n" +
        "    volumes:\n" +
        "      - ./Caddyfile:/etc/caddy/Caddyfile:ro\n" +
        "      - caddy_data:/data\n" +
        "    # Proxy target: 127.0.0.1:" + targetPort;
      var volMatch = out.match(/\nvolumes:\s*(\n|$)/);
      if (volMatch && typeof volMatch.index === "number") {
        var idx = volMatch.index;
        out = out.slice(0, idx) + "\n\n" + caddyBlock + out.slice(idx) + "\n  caddy_data:";
      } else {
        out += "\n\n" + caddyBlock + "\n\nvolumes:\n  caddy_data:";
      }
    }
    return out + "\n";
  }

  function initToolCalculator() {
    var dataEl = document.getElementById("tool-calculator-data");
    if (!dataEl) return;

    var payload = JSON.parse(dataEl.textContent);
    var hp = payload.hardware_profile;
    var dc = payload.docker_compose_template;
    var providers = payload.providers || [];
    var benchmarkModel = payload.benchmark_model || { name: "DeepSeek V4.1 / Flash", blended_per_1m_usd: 0.25 };

    var usersSlider = document.getElementById("calc-users");
    var tokensSlider = document.getElementById("calc-tokens");
    var retentionSelect = document.getElementById("calc-retention");
    var tierButtons = document.querySelectorAll(".seg-btn[data-tier]");

    var portInput = document.getElementById("compose-port");
    var limitsCheckbox = document.getElementById("compose-limits");
    var caddyCheckbox = document.getElementById("compose-caddy");

    var state = {
      users: 10,
      tokensM: 2.0,
      retention: 1.0,
      tier: hp.requires_gpu ? "7b_q4" : "cloud"
    };

    tierButtons.forEach(function (btn) {
      if (btn.getAttribute("data-tier") === state.tier) {
        btn.classList.add("active");
      } else {
        btn.classList.remove("active");
      }
      btn.addEventListener("click", function () {
        state.tier = btn.getAttribute("data-tier");
        tierButtons.forEach(function (b) { b.classList.toggle("active", b === btn); });
        render();
      });
    });

    function matchPlans(totalRam, vcpu, vramGb) {
      var candidates = [];
      var targetCat = vramGb > 0 ? "gpu" : "vps";
      providers.forEach(function (prov) {
        if (prov.category !== targetCat) return;
        (prov.plans || []).forEach(function (plan) {
          var fits = vramGb > 0
            ? plan.vram_gb >= vramGb && plan.ram_gb >= Math.min(totalRam, 32)
            : plan.ram_gb >= totalRam && plan.vcpu >= Math.min(vcpu, 8);
          if (fits) {
            candidates.push({ provider: prov, plan: plan });
          }
        });
      });

      if (candidates.length === 0) {
        providers.forEach(function (prov) {
          if (prov.category !== targetCat) return;
          var plans = (prov.plans || []).slice().sort(function (a, b) { return b.ram_gb - a.ram_gb; });
          if (plans[0]) candidates.push({ provider: prov, plan: plans[0] });
        });
      }

      candidates.sort(function (a, b) { return a.plan.monthly_usd - b.plan.monthly_usd; });
      return candidates.slice(0, 3);
    }

    var latestRamGb = hp.base_ram_gb;
    var latestComposeText = dc.compose_yaml;

    function render() {
      state.users = Number(usersSlider ? usersSlider.value : 10);
      state.tokensM = Number(tokensSlider ? tokensSlider.value : 2.0);
      state.retention = Number(retentionSelect ? retentionSelect.value : 1.0);

      var usersValEl = document.getElementById("val-users");
      var tokensValEl = document.getElementById("val-tokens");
      if (usersValEl) usersValEl.textContent = state.users + " users";
      if (tokensValEl) tokensValEl.textContent = state.tokensM.toFixed(1) + "M / day";

      var extraBlocks = Math.max(0, (state.users - 10) / 10);
      var bd = hp.memory_breakdown_gb;
      var appCore = round2(bd.app_core + extraBlocks * hp.per_10_users_ram_gb * 0.65);
      var dbCache = round2(bd.database_cache + extraBlocks * hp.per_10_users_ram_gb * 0.25);
      var vecIdx = round2(bd.vector_index + extraBlocks * hp.per_10_users_ram_gb * 0.10);
      var osHead = round2(bd.os_headroom);

      var sumRam = round1(appCore + dbCache + vecIdx + osHead);
      var totalRam = Math.max(hp.base_ram_gb, sumRam);
      var vcpu = Math.max(hp.base_vcpu, Math.ceil(hp.base_vcpu + Math.max(0, state.users - 10) / 50));
      var diskGb = Math.round(hp.base_disk_gb * state.retention + state.tokensM * 0.8);
      var vramGb = state.tier === "cloud" ? 0 : Number((hp.gpu_vram_tiers || {})[state.tier] || 6);
      if (vramGb > 0 && totalRam < Math.round(vramGb * 0.8)) {
        totalRam = Math.max(totalRam, Math.round(vramGb * 0.8));
      }
      latestRamGb = totalRam;

      var kpiRam = document.getElementById("kpi-ram");
      var kpiVcpu = document.getElementById("kpi-vcpu");
      var kpiDisk = document.getElementById("kpi-disk");
      var kpiVram = document.getElementById("kpi-vram");
      if (kpiRam) kpiRam.textContent = totalRam.toFixed(1) + " GB";
      if (kpiVcpu) kpiVcpu.textContent = vcpu + " vCPU";
      if (kpiDisk) kpiDisk.textContent = diskGb + " GB";
      if (kpiVram) kpiVram.textContent = vramGb > 0 ? vramGb + " GB VRAM" : "0 GB (API)";

      var denom = appCore + dbCache + vecIdx + osHead || 1;
      var setW = function (id, val) {
        var el = document.getElementById(id);
        if (el) el.style.width = ((val / denom) * 100).toFixed(1) + "%";
      };
      setW("bar-app", appCore);
      setW("bar-db", dbCache);
      setW("bar-vec", vecIdx);
      setW("bar-os", osHead);

      var legEl = document.getElementById("ram-legend-values");
      if (legEl) {
        legEl.innerHTML =
          '<span><i class="dot seg-app"></i>App Core: <strong>' + appCore + ' GB</strong></span>' +
          '<span><i class="dot seg-db"></i>DB/Cache: <strong>' + dbCache + ' GB</strong></span>' +
          '<span><i class="dot seg-vec"></i>Vector Index: <strong>' + vecIdx + ' GB</strong></span>' +
          '<span><i class="dot seg-os"></i>OS Headroom: <strong>' + osHead + ' GB</strong></span>';
      }

      var matched = matchPlans(totalRam, vcpu, vramGb);
      var planList = document.getElementById("recommended-plans");
      if (planList) {
        planList.innerHTML = matched.map(function (m) {
          var url = m.provider.affiliate_url || m.provider.clean_url;
          var rel = m.provider.affiliate_url ? "sponsored nofollow noopener" : "noopener";
          var specs = m.plan.vram_gb > 0
            ? m.plan.vram_gb + "GB VRAM · " + m.plan.ram_gb + "GB RAM · $" + m.plan.hourly_usd + "/hr"
            : m.plan.vcpu + " vCPU · " + m.plan.ram_gb + "GB RAM · " + m.plan.nvme_gb + "GB NVMe";
          return (
            '<div class="plan-row">' +
              '<div class="plan-info">' +
                '<strong>' + escapeHtml(m.plan.name) + '</strong>' +
                '<span>' + escapeHtml(specs) + ' · ' + escapeHtml(m.plan.regions) + '</span>' +
              '</div>' +
              '<div class="plan-price">' +
                '<span class="price-tag tabular">$' + m.plan.monthly_usd.toFixed(2) + '/mo</span>' +
                '<a class="btn btn-primary" href="' + escapeHtml(url) + '" target="_blank" rel="' + rel + '">View Spec</a>' +
              '</div>' +
            '</div>'
          );
        }).join("");
      }

      var tcoEl = document.getElementById("tco-summary");
      if (tcoEl && matched[0]) {
        var infraCost = matched[0].plan.monthly_usd;
        var apiCost = state.tier === "cloud" ? round2(state.tokensM * 30 * (benchmarkModel.blended_per_1m_usd || 0.25)) : 0;
        var totalSelf = round2(infraCost + apiCost);
        var saasScaled = round2(hp.saas_cloud_equivalent_usd_mo * Math.max(1, state.users / 10));
        var delta = round2(saasScaled - totalSelf);
        var msg =
          "<strong>Estimated Monthly TCO:</strong> $" + totalSelf.toFixed(2) + "/mo (" +
          escapeHtml(matched[0].plan.name) + " $" + infraCost.toFixed(2) +
          (apiCost > 0 ? " + ~$" + apiCost.toFixed(2) + " cloud API via " + escapeHtml(benchmarkModel.name) : " · Zero per-token API bill") +
          "). ";
        if (hp.saas_cloud_equivalent_usd_mo > 0) {
          if (delta > 0) {
            msg += "Saves roughly <strong>$" + delta.toFixed(2) + "/mo</strong> vs managed SaaS (~$" + saasScaled.toFixed(0) + "/mo at " + state.users + " users).";
          } else {
            msg += "Dedicated GPU capacity exceeds entry SaaS pricing (~$" + saasScaled.toFixed(0) + "/mo) for privacy & uncapped local throughput.";
          }
        }
        tcoEl.innerHTML = msg;
      }

      updateComposePreview();
    }

    function updateComposePreview() {
      var customPort = portInput ? Number(portInput.value) : dc.default_port;
      var addLimits = limitsCheckbox ? limitsCheckbox.checked : false;
      var addCaddy = caddyCheckbox ? caddyCheckbox.checked : false;
      latestComposeText = buildConfiguredCompose(
        dc.compose_yaml,
        dc.default_port,
        customPort,
        addLimits,
        latestRamGb,
        addCaddy,
        dc.container_service_name
      );
      var preEl = document.getElementById("compose-preview");
      if (preEl) preEl.textContent = latestComposeText;

      var caddyEl = document.getElementById("caddyfile-preview");
      if (caddyEl && dc.reverse_proxy_caddyfile) {
        var caddyText = dc.reverse_proxy_caddyfile;
        if (customPort && dc.default_port && Number(customPort) !== Number(dc.default_port)) {
          var escDef = String(dc.default_port).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
          caddyText = caddyText.replace(new RegExp("127\\.0\\.0\\.1:" + escDef + "\\b", "g"), "127.0.0.1:" + String(customPort));
        }
        caddyEl.textContent = caddyText;
      }
    }

    if (usersSlider) usersSlider.addEventListener("input", render);
    if (tokensSlider) tokensSlider.addEventListener("input", render);
    if (retentionSelect) retentionSelect.addEventListener("change", render);
    if (portInput) portInput.addEventListener("input", updateComposePreview);
    if (limitsCheckbox) limitsCheckbox.addEventListener("change", updateComposePreview);
    if (caddyCheckbox) caddyCheckbox.addEventListener("change", updateComposePreview);

    bindCopyButton(document.getElementById("btn-copy-compose"), function () { return latestComposeText; }, "Copy YAML");
    bindCopyButton(document.getElementById("btn-copy-caddy"), function () {
      var el = document.getElementById("caddyfile-preview");
      return el ? el.textContent : "";
    }, "Copy Caddyfile");

    var dlBtn = document.getElementById("btn-download-compose");
    if (dlBtn) {
      dlBtn.addEventListener("click", function () {
        var blob = new Blob([latestComposeText], { type: "text/yaml;charset=utf-8" });
        var a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "docker-compose.yml";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      });
    }

    render();
  }

  function initLlmPricingCalculator() {
    var dataEl = document.getElementById("llm-pricing-data");
    if (!dataEl) return;

    var payload = JSON.parse(dataEl.textContent);
    var models = payload.models || [];
    var reqsSlider = document.getElementById("llm-reqs");
    var inSlider = document.getElementById("llm-in-tok");
    var outSlider = document.getElementById("llm-out-tok");
    var filterBtns = document.querySelectorAll(".pill-btn[data-llm-filter]");
    var tbody = document.getElementById("llm-cost-tbody");
    var breakevenBox = document.getElementById("gpu-breakeven-box");

    var filterMode = "all";
    filterBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        filterMode = btn.getAttribute("data-llm-filter");
        filterBtns.forEach(function (b) { b.classList.toggle("active", b === btn); });
        render();
      });
    });

    function render() {
      var reqs = Number(reqsSlider ? reqsSlider.value : 2000);
      var inTok = Number(inSlider ? inSlider.value : 2500);
      var outTok = Number(outSlider ? outSlider.value : 600);

      var valReqs = document.getElementById("val-llm-reqs");
      var valIn = document.getElementById("val-llm-in");
      var valOut = document.getElementById("val-llm-out");
      if (valReqs) valReqs.textContent = reqs.toLocaleString() + " req/day";
      if (valIn) valIn.textContent = inTok.toLocaleString() + " tokens";
      if (valOut) valOut.textContent = outTok.toLocaleString() + " tokens";

      var monthlyInM = (reqs * 30 * inTok) / 1_000_000;
      var monthlyOutM = (reqs * 30 * outTok) / 1_000_000;

      var rows = models.filter(function (m) {
        if (filterMode === "open") return m.is_open_weight;
        if (filterMode === "closed") return !m.is_open_weight;
        return true;
      }).map(function (m) {
        var monthlyUsd = monthlyInM * m.input_per_1m_usd + monthlyOutM * m.output_per_1m_usd;
        return { model: m, monthlyUsd: monthlyUsd };
      }).sort(function (a, b) {
        return a.monthlyUsd - b.monthlyUsd;
      });

      if (tbody) {
        tbody.innerHTML = rows.map(function (r) {
          var badge = r.model.is_open_weight
            ? '<span class="badge badge-accent">Open Weights</span>'
            : '<span class="badge">Proprietary</span>';
          return (
            "<tr>" +
              "<td><strong>" + escapeHtml(r.model.name) + "</strong><br><span style='font-size:0.78rem;color:var(--ink-faint)'>" + escapeHtml(r.model.id) + "</span></td>" +
              "<td>" + badge + "</td>" +
              "<td class='tabular'>" + (r.model.context_length ? Math.round(r.model.context_length / 1000) + "K" : "-") + "</td>" +
              "<td class='tabular'>$" + r.model.input_per_1m_usd.toFixed(3) + "</td>" +
              "<td class='tabular'>$" + r.model.output_per_1m_usd.toFixed(3) + "</td>" +
              "<td class='tabular'><strong>$" + r.monthlyUsd.toFixed(2) + "/mo</strong></td>" +
            "</tr>"
          );
        }).join("");
      }

      if (breakevenBox && rows.length > 0) {
        var median = rows[Math.floor(rows.length / 2)];
        var gpuRef = 269.0;
        var summary =
          "Monthly volume: <strong>" + monthlyInM.toFixed(1) + "M input + " + monthlyOutM.toFixed(1) + "M output tokens</strong>. " +
          "Median API spend across filtered models (" + escapeHtml(median.model.name) + "): <strong>$" + median.monthlyUsd.toFixed(2) + "/mo</strong>. ";
        if (median.monthlyUsd > gpuRef) {
          summary += "Exceeds a dedicated 48GB A40 Cloud GPU ($269/mo) — self-hosting via <a href='../tools/vllm/'>vLLM</a> or <a href='../tools/ollama/'>Ollama</a> saves ~$" + (median.monthlyUsd - gpuRef).toFixed(0) + "/mo.";
        } else {
          summary += "Below the $269/mo dedicated 48GB GPU break-even line — serverless Cloud APIs remain cheaper unless data residency requires local weights.";
        }
        breakevenBox.innerHTML = summary;
      }
    }

    if (reqsSlider) reqsSlider.addEventListener("input", render);
    if (inSlider) inSlider.addEventListener("input", render);
    if (outSlider) outSlider.addEventListener("input", render);
    render();
  }

  document.addEventListener("DOMContentLoaded", function () {
    initThemeToggle();
    initToolCalculator();
    initLlmPricingCalculator();
  });
})();
