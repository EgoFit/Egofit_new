(function () {
    "use strict";

    function dateKeyInTimezone(timezoneName) {
        try {
            var parts = new Intl.DateTimeFormat("en", {
                timeZone: timezoneName,
                year: "numeric",
                month: "2-digit",
                day: "2-digit"
            }).formatToParts(new Date());
            var values = {};
            parts.forEach(function (part) {
                if (part.type !== "literal") values[part.type] = part.value;
            });
            return values.year + "-" + values.month + "-" + values.day;
        } catch (_error) {
            var now = new Date();
            return now.getFullYear() + "-" + String(now.getMonth() + 1).padStart(2, "0") + "-" + String(now.getDate()).padStart(2, "0");
        }
    }

    function announceFailure(prompt, message) {
        var feedback = prompt.querySelector("[data-workout-readiness-feedback]");
        if (!feedback) return;
        feedback.textContent = message || "ثبت انتخاب ممکن نشد. اتصال خود را بررسی و دوباره تلاش کنید.";
        feedback.hidden = false;
    }

    document.addEventListener("DOMContentLoaded", function () {
        var sessions = Array.from(document.querySelectorAll("details[data-workout-day-id]"));
        sessions.forEach(function (session) {
            var prompt = session.querySelector("[data-workout-readiness-prompt]");
            if (!prompt) return;

            session.addEventListener("toggle", function () {
                if (!session.open) {
                    prompt.hidden = true;
                    return;
                }

                sessions.forEach(function (otherSession) {
                    if (otherSession !== session && otherSession.open) {
                        otherSession.open = false;
                    }
                });

                var form = session.closest("[data-workout-readiness-form]");
                var timezoneName = form && form.dataset.readinessTimezone;
                if (session.dataset.readinessDate === dateKeyInTimezone(timezoneName)) {
                    prompt.hidden = false;
                }
            });

            prompt.querySelectorAll("[data-workout-readiness-choice]").forEach(function (button) {
                button.addEventListener("click", function () {
                    var form = session.closest("[data-workout-readiness-form]");
                    var endpoint = form && form.dataset.readinessUrl;
                    var csrf = form && form.querySelector('[name="csrfmiddlewaretoken"]');
                    if (!endpoint || !csrf) {
                        announceFailure(prompt, "ثبت انتخاب در این صفحه در دسترس نیست.");
                        return;
                    }

                    var buttons = Array.from(prompt.querySelectorAll("button"));
                    buttons.forEach(function (item) { item.disabled = true; });
                    var body = new URLSearchParams();
                    body.set("decision", button.dataset.workoutReadinessChoice);
                    body.set("readiness_adjustment_date", session.dataset.readinessDate || "");
                    body.set("csrfmiddlewaretoken", csrf.value);

                    fetch(endpoint, {
                        method: "POST",
                        body: body,
                        credentials: "same-origin",
                        headers: {
                            "X-Requested-With": "XMLHttpRequest",
                            "Accept": "application/json",
                            "X-CSRFToken": csrf.value
                        }
                    }).then(function (response) {
                        return response.json().then(function (payload) {
                            if (!response.ok || !payload.ok) {
                                throw new Error(payload.message || "ثبت انتخاب ممکن نشد.");
                            }
                            return payload;
                        });
                    }).then(function () {
                        var url = new URL(window.location.href);
                        url.searchParams.set("open_program", form.dataset.programId);
                        url.searchParams.set("open_day", session.dataset.workoutDayId);
                        window.location.assign(url.toString());
                    }).catch(function (error) {
                        buttons.forEach(function (item) { item.disabled = false; });
                        announceFailure(prompt, error.message);
                    });
                });
            });
        });
    });
})();
