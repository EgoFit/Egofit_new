(function () {
    "use strict";

    function initCarousel(root) {
        var track = root.querySelector("[data-carousel-track]");
        var slides = track ? Array.prototype.slice.call(track.querySelectorAll("[data-carousel-slide]")) : [];
        var controls = root.querySelector("[data-carousel-controls]");
        var previous = root.querySelector("[data-carousel-previous]");
        var next = root.querySelector("[data-carousel-next]");
        var status = root.querySelector("[data-carousel-status]");
        if (!track || !slides.length || !controls || !previous || !next || !status) return;

        var current = 0;
        var locale = document.documentElement.lang || "fa-IR";
        var numberFormat = new Intl.NumberFormat(locale);
        var fromLabel = root.getAttribute("data-from-label") || "از";
        var isRtl = window.getComputedStyle(root).direction === "rtl";
        root.setAttribute("data-enhanced", "true");
        root.setAttribute("tabindex", "0");
        controls.hidden = slides.length < 2;

        function setInert(element, inert) {
            if (inert) {
                element.setAttribute("inert", "");
                element.inert = true;
            } else {
                element.removeAttribute("inert");
                element.inert = false;
            }
        }

        function setOpen(slide, open, moveFocus) {
            var front = slide.querySelector("[data-card-front]");
            var details = slide.querySelector("[data-card-details]");
            var openButton = slide.querySelector("[data-card-open]");
            var closeButton = slide.querySelector("[data-card-close]");
            if (!front || !details || !openButton || !closeButton) return;

            slide.classList.toggle("is-open", open);
            openButton.setAttribute("aria-expanded", String(open));
            front.setAttribute("aria-hidden", String(open));
            details.setAttribute("aria-hidden", String(!open));
            setInert(front, open);
            setInert(details, !open);
            if (moveFocus) (open ? closeButton : openButton).focus();
        }

        function update(index) {
            setOpen(slides[current], false, false);
            current = (index + slides.length) % slides.length;
            track.style.transform = "translateX(-" + (current * 100) + "%)";
            slides.forEach(function (slide, slideIndex) {
                var active = slideIndex === current;
                slide.setAttribute("aria-hidden", String(!active));
                setInert(slide, !active);
            });
            var position = numberFormat.format(current + 1);
            var total = numberFormat.format(slides.length);
            status.textContent = position + " " + fromLabel + " " + total + " · " + slides[current].querySelector("[data-card-open]").textContent.trim();
            slides[current].setAttribute("aria-label", position + " " + fromLabel + " " + total);
        }

        slides.forEach(function (slide) {
            var openButton = slide.querySelector("[data-card-open]");
            var closeButton = slide.querySelector("[data-card-close]");
            if (openButton) openButton.addEventListener("click", function () { setOpen(slide, true, true); });
            if (closeButton) closeButton.addEventListener("click", function () { setOpen(slide, false, true); });
        });

        previous.addEventListener("click", function () { update(current - 1); });
        next.addEventListener("click", function () { update(current + 1); });
        root.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && slides[current].classList.contains("is-open")) {
                event.preventDefault();
                setOpen(slides[current], false, true);
                return;
            }
            if (event.target !== root) return;
            if (event.key === "ArrowLeft") {
                event.preventDefault();
                update(current + (isRtl ? 1 : -1));
            } else if (event.key === "ArrowRight") {
                event.preventDefault();
                update(current + (isRtl ? -1 : 1));
            }
        });

        update(0);
    }

    document.querySelectorAll("[data-mood-supplement-carousel]").forEach(initCarousel);
})();
