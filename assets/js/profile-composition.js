(function () {
    "use strict";

    var payload = document.getElementById("profile-body-composition-data");
    if (!payload || typeof window.Chart === "undefined") {
        return;
    }

    var data;
    try {
        data = JSON.parse(payload.textContent || "{}");
    } catch (error) {
        return;
    }

    var digits = "۰۱۲۳۴۵۶۷۸۹";
    function persianDigits(value) {
        return String(value).replace(/\d/g, function (digit) {
            return digits[Number(digit)];
        });
    }

    function formatNumber(value, precision) {
        if (value === null || value === undefined || Number.isNaN(Number(value))) {
            return "—";
        }
        return persianDigits(Number(value).toFixed(precision || 0)).replace(".", "٫");
    }

    function themeColors() {
        var darkMode = document.documentElement.classList.contains("dark");
        return {
            darkMode: darkMode,
            axis: darkMode ? "#cbd5e1" : "#64748b",
            grid: darkMode ? "rgba(148, 163, 184, .18)" : "rgba(148, 163, 184, .14)",
            tooltipBackground: darkMode ? "rgba(15, 23, 42, .97)" : "rgba(15, 23, 42, .93)",
            tooltipTitle: "#f8fafc",
            tooltipBody: "#e2e8f0",
            fat: darkMode ? "#fb8a70" : "#f97355",
            fatStart: darkMode ? "#ff9f86" : "#ff9a7c",
            fatEnd: darkMode ? "#e85d48" : "#ef6048",
            muscle: darkMode ? "#2dd4bf" : "#0f9b8e",
            muscleStart: darkMode ? "#2dd4bf" : "#2bbbad",
            muscleEnd: darkMode ? "#0f766e" : "#0b7f75",
            surface: darkMode ? "#0f172a" : "#ffffff",
        };
    }

    function horizontalGradient(context, startColor, endColor) {
        var chart = context.chart;
        var area = chart.chartArea;
        if (!area) {
            return startColor;
        }
        var gradient = chart.ctx.createLinearGradient(area.left, 0, area.right, 0);
        gradient.addColorStop(0, startColor);
        gradient.addColorStop(1, endColor);
        return gradient;
    }

    function verticalGradient(context, startColor, endColor) {
        var chart = context.chart;
        var area = chart.chartArea;
        if (!area) {
            return startColor;
        }
        var gradient = chart.ctx.createLinearGradient(0, area.top, 0, area.bottom);
        gradient.addColorStop(0, startColor);
        gradient.addColorStop(1, endColor);
        return gradient;
    }

    var barValueLabels = {
        id: "compositionBarValueLabels",
        afterDatasetsDraw: function (chart) {
            var context = chart.ctx;
            chart.data.datasets.forEach(function (dataset, datasetIndex) {
                var meta = chart.getDatasetMeta(datasetIndex);
                if (meta.hidden) {
                    return;
                }
                meta.data.forEach(function (element, index) {
                    var value = dataset.data[index];
                    if (value === null || value === undefined || Number(value) < 10) {
                        return;
                    }
                    var position = element.tooltipPosition();
                    context.save();
                    context.fillStyle = dataset.labelColor || "#ffffff";
                    context.font = "800 10px YekanBakh, Tahoma, sans-serif";
                    context.textAlign = "center";
                    context.textBaseline = "middle";
                    context.fillText(formatNumber(value, 1) + "٪", position.x, position.y);
                    context.restore();
                });
            });
        },
    };

    var activeCharts = [];

    function destroyCharts() {
        activeCharts.forEach(function (chart) {
            chart.destroy();
        });
        activeCharts = [];
    }

    function buildCharts() {
        var colors = themeColors();
        window.Chart.defaults.font.family = "YekanBakh, Tahoma, sans-serif";
        window.Chart.defaults.font.size = 11;
        window.Chart.defaults.color = colors.axis;

        var comparison = data.comparison || {};
        var comparisonCanvas = document.querySelector("[data-profile-comparison-chart]");
        if (comparisonCanvas && comparison.available) {
            var fallbackValues = comparison.values || [];
            var bodyFat = comparison.body_fat || {};
            var muscle = comparison.muscle || {};
            var userFat = bodyFat.user !== undefined ? bodyFat.user : fallbackValues[0];
            var averageFat = bodyFat.average !== undefined ? bodyFat.average : fallbackValues[1];
            var userMuscle = muscle.user !== undefined ? muscle.user : (userFat !== undefined ? 100 - userFat : null);
            var averageMuscle = muscle.average !== undefined ? muscle.average : (averageFat !== undefined ? 100 - averageFat : null);

            activeCharts.push(new window.Chart(comparisonCanvas, {
                type: "bar",
                data: {
                    labels: comparison.labels || ["شما", "میانگین کاربران هم‌جنس"],
                    datasets: [
                        {
                            label: "چربی",
                            data: [userFat, averageFat],
                            stack: "composition",
                            backgroundColor: function (context) {
                                return horizontalGradient(context, colors.fatStart, colors.fatEnd);
                            },
                            borderWidth: 0,
                            borderRadius: 7,
                            barThickness: 30,
                            labelColor: "#ffffff",
                        },
                        {
                            label: "عضلهٔ برآوردی",
                            data: [userMuscle, averageMuscle],
                            stack: "composition",
                            backgroundColor: function (context) {
                                return horizontalGradient(context, colors.muscleStart, colors.muscleEnd);
                            },
                            borderWidth: 0,
                            borderRadius: 7,
                            barThickness: 30,
                            labelColor: "#063f3a",
                        },
                    ],
                },
                options: {
                    indexAxis: "y",
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: { duration: 700, easing: "easeOutQuart" },
                    interaction: { mode: "index", intersect: false },
                    layout: { padding: { top: 2, right: 2, bottom: 0, left: 2 } },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            rtl: true,
                            backgroundColor: colors.tooltipBackground,
                            titleColor: colors.tooltipTitle,
                            bodyColor: colors.tooltipBody,
                            padding: 12,
                            cornerRadius: 12,
                            boxPadding: 5,
                            callbacks: {
                                label: function (context) {
                                    return " " + context.dataset.label + ": " + formatNumber(context.parsed.x, 1) + "٪";
                                },
                            },
                        },
                    },
                    scales: {
                        x: {
                            stacked: true,
                            min: 0,
                            max: 100,
                            border: { display: false },
                            grid: { color: colors.grid, drawTicks: false },
                            ticks: {
                                color: colors.axis,
                                stepSize: 25,
                                padding: 8,
                                font: { size: 10, weight: "600" },
                                callback: function (value) {
                                    return formatNumber(value, 0) + "٪";
                                },
                            },
                        },
                        y: {
                            stacked: true,
                            position: "right",
                            border: { display: false },
                            grid: { display: false },
                            ticks: {
                                color: colors.axis,
                                padding: 10,
                                font: { size: 11, weight: "800" },
                            },
                        },
                    },
                },
                plugins: [barValueLabels],
            }));
        }

        var progress = data.progress || {};
        var progressCanvas = document.querySelector("[data-profile-progress-chart]");
        if (progressCanvas && progress.available) {
            var bodyFatSeries = progress.body_fat || [];
            var muscleSeries = progress.muscle_percent || bodyFatSeries.map(function (value) {
                return value === null || value === undefined ? null : Math.round((100 - value) * 10) / 10;
            });

            activeCharts.push(new window.Chart(progressCanvas, {
                type: "line",
                data: {
                    labels: (progress.labels || []).map(persianDigits),
                    datasets: [
                        {
                            label: "درصد چربی",
                            data: bodyFatSeries,
                            borderColor: colors.fat,
                            backgroundColor: function (context) {
                                return verticalGradient(
                                    context,
                                    colors.darkMode ? "rgba(251, 138, 112, .2)" : "rgba(249, 115, 85, .16)",
                                    "rgba(249, 115, 85, 0)"
                                );
                            },
                            pointBackgroundColor: colors.surface,
                            pointBorderColor: colors.fat,
                            pointBorderWidth: 2,
                            pointRadius: 2.5,
                            pointHoverRadius: 5,
                            borderWidth: 2.5,
                            tension: .36,
                            spanGaps: true,
                            fill: true,
                        },
                        {
                            label: "درصد عضلهٔ برآوردی",
                            data: muscleSeries,
                            borderColor: colors.muscle,
                            backgroundColor: function (context) {
                                return verticalGradient(
                                    context,
                                    colors.darkMode ? "rgba(45, 212, 191, .18)" : "rgba(15, 155, 142, .14)",
                                    "rgba(15, 155, 142, 0)"
                                );
                            },
                            pointBackgroundColor: colors.surface,
                            pointBorderColor: colors.muscle,
                            pointBorderWidth: 2,
                            pointRadius: 2.5,
                            pointHoverRadius: 5,
                            borderWidth: 2.5,
                            tension: .36,
                            spanGaps: true,
                            fill: true,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: "index", intersect: false },
                    animation: { duration: 800, easing: "easeOutQuart" },
                    layout: { padding: { top: 6, right: 2, bottom: 0, left: 2 } },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            rtl: true,
                            backgroundColor: colors.tooltipBackground,
                            titleColor: colors.tooltipTitle,
                            bodyColor: colors.tooltipBody,
                            padding: 12,
                            cornerRadius: 12,
                            boxPadding: 5,
                            callbacks: {
                                title: function (items) {
                                    return items.length ? items[0].label : "";
                                },
                                label: function (context) {
                                    return " " + context.dataset.label + ": " + formatNumber(context.parsed.y, 1) + "٪";
                                },
                            },
                        },
                    },
                    scales: {
                        x: {
                            border: { display: false },
                            grid: { display: false },
                            ticks: {
                                color: colors.axis,
                                maxRotation: 0,
                                autoSkip: true,
                                maxTicksLimit: 7,
                                padding: 8,
                                font: { size: 10, weight: "600" },
                            },
                        },
                        y: {
                            min: 0,
                            max: 100,
                            position: "right",
                            border: { display: false },
                            grid: { color: colors.grid, drawTicks: false },
                            ticks: {
                                color: colors.axis,
                                stepSize: 25,
                                padding: 8,
                                font: { size: 10, weight: "600" },
                                callback: function (value) {
                                    return formatNumber(value, 0) + "٪";
                                },
                            },
                        },
                    },
                },
            }));
        }
    }

    buildCharts();

    if (typeof window.MutationObserver !== "undefined") {
        var themeObserver = new window.MutationObserver(function () {
            window.requestAnimationFrame(function () {
                destroyCharts();
                buildCharts();
            });
        });
        themeObserver.observe(document.documentElement, {
            attributes: true,
            attributeFilter: ["class", "data-theme"],
        });
    }
})();
