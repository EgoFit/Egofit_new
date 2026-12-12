(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        document.querySelectorAll("[data-guidance-plan]").forEach(function (plan) {
            var tabs = plan.querySelectorAll("[data-guidance-day-tab]");
            if (!tabs.length) return;
            function select(day) {
                tabs.forEach(function (tab) {
                    tab.classList.toggle("is-active", tab.getAttribute("data-guidance-day-tab") === day);
                });
                plan.querySelectorAll("[data-guidance-day]").forEach(function (row) {
                    row.hidden = row.getAttribute("data-guidance-day") !== day;
                });
            }
            tabs.forEach(function (tab) {
                tab.addEventListener("click", function () { select(tab.getAttribute("data-guidance-day-tab")); });
            });
            var selected = plan.querySelector("[data-guidance-day-tab].is-active") || tabs[0];
            select(selected.getAttribute("data-guidance-day-tab"));
        });
    });
})();
