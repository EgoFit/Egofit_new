(function () {
    "use strict";

    var moodDefinitions = [
        ["anxiety", "میزان اضطراب", "#ef4444"],
        ["motivation", "میزان انگیزه", "#2563eb"],
        ["sleep", "کیفیت خواب", "#8b5cf6"],
        ["training", "رضایت از کیفیت تمرین", "#10b981"],
        ["readiness", "آمادگی تمرین", "#06b6d4"],
        ["fatigue", "خستگی", "#f97316"],
        ["soreness", "کوفتگی عضلانی", "#ec4899"]
    ];

    function getThemeColors() {
        var dark = document.documentElement.classList.contains("dark");
        return {
            text: dark ? "#cbd5e1" : "#475569",
            grid: dark ? "rgba(148, 163, 184, 0.16)" : "rgba(148, 163, 184, 0.2)"
        };
    }

    function normalizeJalaliDate(value) {
        var latin = String(value || "")
            .replace(/[۰-۹]/g, function (digit) { return String("۰۱۲۳۴۵۶۷۸۹".indexOf(digit)); })
            .replace(/[٠-٩]/g, function (digit) { return String("٠١٢٣٤٥٦٧٨٩".indexOf(digit)); })
            .trim();
        if (!latin) return { value: "", valid: true };
        var match = latin.match(/^(\d{4})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{1,2})$/);
        if (!match) return { value: "", valid: false };
        var year = Number(match[1]);
        var month = Number(match[2]);
        var day = Number(match[3]);
        if (year < 1200 || month < 1 || month > 12 || day < 1 || day > 31 || (month > 6 && day > 30)) {
            return { value: "", valid: false };
        }
        return { value: String(year).padStart(4, "0") + "/" + String(month).padStart(2, "0") + "/" + String(day).padStart(2, "0"), valid: true };
    }

    function formatJalaliDate(date) {
        var parts = new Intl.DateTimeFormat("en-US-u-ca-persian-nu-latn", {
            year: "numeric", month: "2-digit", day: "2-digit"
        }).formatToParts(date);
        var values = {};
        parts.forEach(function (part) { if (part.type !== "literal") values[part.type] = part.value; });
        var latin = values.year + "/" + values.month.padStart(2, "0") + "/" + values.day.padStart(2, "0");
        return latin.replace(/\d/g, function (digit) { return "۰۱۲۳۴۵۶۷۸۹"[Number(digit)]; });
    }

    function formatPersianNumber(value) {
        return String(value).replace(/\d/g, function (digit) { return "۰۱۲۳۴۵۶۷۸۹"[Number(digit)]; });
    }

    function renderMoodChart(canvas, moodPayload) {
        var labels = moodPayload.labels || [];
        var series = moodPayload.series || {};
        var card = canvas.closest(".mood-chart-card") || document;
        var controls = card.querySelector("[data-mood-chart-controls]");
        var wrap = card.querySelector("[data-mood-chart-wrap]");
        var empty = card.querySelector("[data-mood-chart-empty]");
        var status = card.querySelector("[data-mood-chart-status]");

        function update() {
            var startInput = controls && controls.querySelector("[data-mood-chart-start]").value;
            var endInput = controls && controls.querySelector("[data-mood-chart-end]").value;
            var startDate = normalizeJalaliDate(startInput);
            var endDate = normalizeJalaliDate(endInput);
            var start = startDate.value;
            var end = endDate.value;
            var selectedKeys = controls
                ? Array.from(controls.querySelectorAll("[data-mood-chart-metric]:checked")).map(function (input) { return input.value; })
                : moodDefinitions.map(function (definition) { return definition[0]; });
            var colors = getThemeColors();

            if (!startDate.valid || !endDate.valid || (start && end && start > end)) {
                if (status) status.textContent = !startDate.valid || !endDate.valid
                    ? "تاریخ را به‌شکل سال/ماه/روز شمسی وارد کنید."
                    : "تاریخ شروع باید قبل از تاریخ پایان باشد.";
                if (wrap) wrap.hidden = true;
                if (empty) empty.hidden = false;
                if (canvas._moodChart) {
                    canvas._moodChart.destroy();
                    canvas._moodChart = null;
                }
                return;
            }

            var indexes = labels.map(function (_, index) { return index; }).filter(function (index) {
                var date = labels[index];
                return (!start || (date && date >= start)) && (!end || (date && date <= end));
            });
            var selectedDefinitions = moodDefinitions.filter(function (definition) { return selectedKeys.indexOf(definition[0]) !== -1; });
            var datasets = selectedDefinitions.map(function (definition) {
                var values = series[definition[0]] || [];
                return {
                    label: definition[1],
                    data: indexes.map(function (index) { return values[index] === undefined ? null : values[index]; }),
                    borderColor: definition[2],
                    backgroundColor: definition[2],
                    borderWidth: 2,
                    pointRadius: 3,
                    pointHoverRadius: 5,
                    tension: 0.3,
                    spanGaps: true,
                    fill: false
                };
            });
            var hasValues = datasets.some(function (dataset) {
                return dataset.data.some(function (value) { return value !== null && value !== ""; });
            });

            if (wrap) wrap.hidden = !hasValues;
            if (empty) empty.hidden = hasValues;
            if (status) {
                status.textContent = hasValues
                    ? "نمایش " + formatPersianNumber(indexes.length) + " روز و " + formatPersianNumber(selectedDefinitions.length) + " شاخص"
                    : "برای این بازه و شاخص‌های انتخاب‌شده داده‌ای وجود ندارد.";
            }
            if (!hasValues) {
                if (canvas._moodChart) {
                    canvas._moodChart.destroy();
                    canvas._moodChart = null;
                }
                return;
            }

            var chartData = { labels: indexes.map(function (index) { return labels[index]; }), datasets: datasets };
            if (canvas._moodChart) {
                canvas._moodChart.data = chartData;
                canvas._moodChart.options.scales.y.ticks.color = colors.text;
                canvas._moodChart.options.scales.y.grid.color = colors.grid;
                canvas._moodChart.options.scales.x.ticks.color = colors.text;
                canvas._moodChart.options.scales.x.grid.color = colors.grid;
                canvas._moodChart.update();
                return;
            }

            canvas._moodChart = new Chart(canvas.getContext("2d"), {
                type: "line",
                data: chartData,
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: "index", intersect: false },
                    plugins: {
                        legend: { display: !controls, position: "bottom", labels: { color: colors.text, usePointStyle: true, padding: 16 } },
                        tooltip: { rtl: true }
                    },
                    scales: {
                        y: { min: 0, max: 10, ticks: { stepSize: 1, color: colors.text }, grid: { color: colors.grid } },
                        x: { ticks: { color: colors.text, maxRotation: 45, minRotation: 0 }, grid: { color: colors.grid } }
                    }
                }
            });
        }

        canvas._updateMoodChart = update;
        if (controls && !controls.dataset.moodChartBound) {
            controls.dataset.moodChartBound = "true";
            controls.addEventListener("change", function (event) {
                if (event.target.matches("[data-mood-chart-start], [data-mood-chart-end]")) {
                    var allDates = !controls.querySelector("[data-mood-chart-start]").value && !controls.querySelector("[data-mood-chart-end]").value;
                    controls.querySelectorAll("[data-mood-chart-range]").forEach(function (button) {
                        var active = allDates && button.dataset.moodChartRange === "all";
                        button.classList.toggle("is-active", active);
                        button.setAttribute("aria-pressed", active ? "true" : "false");
                    });
                }
                canvas._updateMoodChart();
            });
            controls.addEventListener("click", function (event) {
                var rangeButton = event.target.closest("[data-mood-chart-range]");
                var resetButton = event.target.closest("[data-mood-chart-reset]");
                if (!rangeButton && !resetButton) return;

                var startInput = controls.querySelector("[data-mood-chart-start]");
                var endInput = controls.querySelector("[data-mood-chart-end]");
                if (resetButton || rangeButton.dataset.moodChartRange === "all") {
                    startInput.value = "";
                    endInput.value = "";
                } else {
                    var todayParts = String(controls.dataset.today || "").split("-").map(Number);
                    var endDate = todayParts.length === 3 && todayParts.every(Number.isFinite)
                        ? new Date(todayParts[0], todayParts[1] - 1, todayParts[2])
                        : new Date();
                    var startDate = new Date(endDate.getFullYear(), endDate.getMonth(), endDate.getDate());
                    startDate.setDate(startDate.getDate() - Number(rangeButton.dataset.moodChartRange) + 1);
                    startInput.value = formatJalaliDate(startDate);
                    endInput.value = formatJalaliDate(endDate);
                }
                if (resetButton) {
                    controls.querySelectorAll("[data-mood-chart-metric]").forEach(function (input) { input.checked = true; });
                }
                controls.querySelectorAll("[data-mood-chart-range]").forEach(function (button) {
                    var active = !resetButton && button === rangeButton;
                    button.classList.toggle("is-active", active);
                    button.setAttribute("aria-pressed", active ? "true" : "false");
                });
                canvas._updateMoodChart();
            });
        }
        update();
    }

    function renderHeartRateChart(canvas, heartRatePayload) {
        var labels = heartRatePayload.labels || [];
        var values = heartRatePayload.data || [];
        var card = canvas.closest(".mood-heart-rate-card") || document;
        var controls = card.querySelector("[data-heart-rate-controls]");
        var status = card.querySelector("[data-heart-rate-status]");

        function update() {
            var currentColors = getThemeColors();
            var requestedCount = controls ? Number(controls.querySelector("[data-heart-rate-limit]").value) : labels.length;
            var shownCount = Math.min(requestedCount || labels.length, labels.length);
            var firstIndex = Math.max(0, labels.length - shownCount);
            var chartData = {
                labels: labels.slice(firstIndex),
                datasets: [{
                    label: "ضربان قلب (BPM)",
                    data: values.slice(firstIndex),
                    borderColor: "#f59e0b",
                    backgroundColor: "rgba(245, 158, 11, 0.14)",
                    borderWidth: 3,
                    pointRadius: 4,
                    pointHoverRadius: 6,
                    tension: 0.3,
                    fill: true
                }]
            };

            if (status) {
                status.textContent = shownCount < requestedCount
                    ? "نمایش همهٔ " + formatPersianNumber(shownCount) + " ثبت موجود"
                    : "نمایش " + formatPersianNumber(shownCount) + " ثبت اخیر از " + formatPersianNumber(labels.length) + " ثبت";
            }
            if (canvas._heartRateChart) {
                canvas._heartRateChart.data = chartData;
                canvas._heartRateChart.options.plugins.legend.labels.color = currentColors.text;
                canvas._heartRateChart.options.scales.y.ticks.color = currentColors.text;
                canvas._heartRateChart.options.scales.y.grid.color = currentColors.grid;
                canvas._heartRateChart.options.scales.x.ticks.color = currentColors.text;
                canvas._heartRateChart.options.scales.x.grid.color = currentColors.grid;
                canvas._heartRateChart.update();
                return;
            }

            canvas._heartRateChart = new Chart(canvas.getContext("2d"), {
                type: "line",
                data: chartData,
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: "index", intersect: false },
                    plugins: {
                        legend: { position: "bottom", labels: { color: currentColors.text, usePointStyle: true, padding: 16 } },
                        tooltip: { rtl: true, callbacks: { label: function (context) { return " " + context.parsed.y + " BPM"; } } }
                    },
                    scales: {
                        y: { suggestedMin: 40, suggestedMax: 180, ticks: { color: currentColors.text, callback: function (value) { return value + " BPM"; } }, grid: { color: currentColors.grid } },
                        x: { ticks: { color: currentColors.text, maxRotation: 45, minRotation: 0 }, grid: { color: currentColors.grid } }
                    }
                }
            });
        }

        canvas._updateHeartRateChart = update;
        if (controls && !controls.dataset.heartRateChartBound) {
            controls.dataset.heartRateChartBound = "true";
            controls.addEventListener("change", function () { canvas._updateHeartRateChart(); });
        }
        update();
    }

    function renderMoodCharts() {
        if (typeof Chart === "undefined") return;
        var payloadNode = document.getElementById("mood-trend-data");
        if (!payloadNode) return;
        var payload = JSON.parse(payloadNode.textContent || "{}");
        var moodPayload = payload.mood || {};
        var heartRatePayload = payload.heart_rate || {};

        document.querySelectorAll("[data-mood-chart]").forEach(function (canvas) { renderMoodChart(canvas, moodPayload); });
        document.querySelectorAll("[data-heart-rate-chart]").forEach(function (canvas) { renderHeartRateChart(canvas, heartRatePayload); });
    }

    document.addEventListener("DOMContentLoaded", renderMoodCharts);
    document.addEventListener("themechange", renderMoodCharts);
})();
