const { test, expect } = require("@playwright/test");
const fs = require("fs");
const path = require("path");

const projectRoot = path.resolve(__dirname, "../..");

async function addStyles(page, files) {
  for (const file of files) {
    await page.addStyleTag({
      content: fs.readFileSync(path.join(projectRoot, file), "utf8"),
    });
  }
}

const STYLES = ["assets/css/tokens.css", "assets/css/app.css", "assets/css/nutrition.css"];

test("somatotype CTA is a modern 44px button without layout overflow", async ({ page }) => {
  await page.setContent(`
    <body>
      <section class="somatotype-hero">
        <div class="somatotype-hero__head">
          <div class="somatotype-hero__intro"><h3>سوماتوتیپ</h3><p>توضیح</p></div>
          <a class="somatotype-cta" href="#">تنظیم ترجیحات غذایی</a>
        </div>
      </section>
    </body>
  `);
  await addStyles(page, STYLES);

  for (const width of [320, 440, 760, 970]) {
    await page.setViewportSize({ width, height: 800 });
    const metrics = await page.evaluate(() => {
      const cta = document.querySelector(".somatotype-cta");
      const style = getComputedStyle(cta);
      return {
        height: cta.getBoundingClientRect().height,
        radius: parseFloat(style.borderTopLeftRadius),
        gradient: style.backgroundImage.includes("gradient"),
        overflow: document.documentElement.scrollWidth - window.innerWidth,
      };
    });
    expect(metrics.height).toBeGreaterThanOrEqual(44);
    expect(metrics.radius).toBeGreaterThanOrEqual(12);
    expect(metrics.gradient).toBeTruthy();
    expect(metrics.overflow).toBeLessThanOrEqual(1);
  }
});

test("nutrition preferences layout is responsive and never overflows", async ({ page }) => {
  await page.setContent(`
    <body>
      <section class="nutrition-preferences">
        <header class="nutrition-preferences__header"><h1>ترجیحات غذایی</h1></header>
        <div class="nutrition-preferences__layout">
          <form class="nutrition-form">
            <section class="nutrition-card">
              <div class="nutrition-goal-grid">
                <label class="nutrition-goal-card"><input type="radio" name="g"><span class="nutrition-goal-card__body"><strong>کاهش</strong></span></label>
                <label class="nutrition-goal-card"><input type="radio" name="g"><span class="nutrition-goal-card__body"><strong>حفظ</strong></span></label>
                <label class="nutrition-goal-card"><input type="radio" name="g"><span class="nutrition-goal-card__body"><strong>افزایش</strong></span></label>
                <label class="nutrition-goal-card"><input type="radio" name="g"><span class="nutrition-goal-card__body"><strong>نامشخص</strong></span></label>
              </div>
            </section>
            <section class="nutrition-card"><div class="nutrition-grid-3"><div class="field-group"><input></div><div class="field-group"><input></div><div class="field-group"><input></div></div></section>
          </form>
          <aside class="nutrition-preview"><h2>پیش‌نمایش</h2><div class="nutrition-preview__stat"><strong>2000</strong></div></aside>
        </div>
      </section>
    </body>
  `);
  await addStyles(page, STYLES);

  for (const width of [320, 440, 760, 970]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth
    );
    expect(overflow).toBeLessThanOrEqual(1);
  }

  await page.setViewportSize({ width: 970, height: 900 });
  const columns = await page.evaluate(
    () => getComputedStyle(document.querySelector(".nutrition-preferences__layout")).gridTemplateColumns.split(" ").length
  );
  expect(columns).toBe(2);
});

test("structured exclusions and cuisine choices stay readable across screen widths", async ({ page }) => {
  await page.setContent(`
    <body>
      <section class="nutrition-card">
        <div class="nutrition-chip-grid">
          <ul>
            <li><label><input type="checkbox" checked><span>بدون لبنیات</span></label></li>
            <li><label><input type="checkbox"><span>بدون گلوتن</span></label></li>
            <li><label><input type="checkbox"><span>مرغ و پرندگان</span></label></li>
            <li><label><input type="checkbox"><span>آشپزی مدیترانه‌ای</span></label></li>
            <li><label><input type="checkbox"><span>غذاهای ایرانی با توضیح طولانی برای بررسی شکستن متن در عرض کم</span></label></li>
          </ul>
        </div>
      </section>
    </body>
  `);
  await addStyles(page, STYLES);

  for (const width of [320, 375, 440, 760, 970, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.mouse.move(width - 4, 796);
    const metrics = await page.evaluate(() => {
      const grid = document.querySelector(".nutrition-chip-grid ul");
      const chips = [...grid.querySelectorAll("label")];
      const gridRect = grid.getBoundingClientRect();
      return {
        pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
        gridOverflow: grid.scrollWidth - grid.clientWidth,
        chipsInsideGrid: chips.every((chip) => {
          const rect = chip.getBoundingClientRect();
          return rect.left >= gridRect.left - 1 && rect.right <= gridRect.right + 1;
        }),
        selectedBorder: getComputedStyle(chips[0]).borderTopColor,
        selectedBackground: getComputedStyle(chips[0]).backgroundColor,
        unselectedBorder: getComputedStyle(chips[1]).borderTopColor,
        unselectedBackground: getComputedStyle(chips[1]).backgroundColor,
      };
    });
    expect(metrics.pageOverflow).toBeLessThanOrEqual(1);
    expect(metrics.gridOverflow).toBeLessThanOrEqual(1);
    expect(metrics.chipsInsideGrid).toBeTruthy();
    expect(metrics.selectedBorder).not.toBe(metrics.unselectedBorder);
    expect(metrics.selectedBackground).not.toBe(metrics.unselectedBackground);
  }
});

test("manual plan table scrolls inside its wrapper instead of the page", async ({ page }) => {
  await page.setContent(`
    <body>
      <section class="nutrition-plan-editor">
        <div class="nutrition-plan-table-wrap">
          <table class="nutrition-plan-table">
            <thead><tr><th>غذا</th><th>مقدار</th><th>وعده</th><th>کالری</th><th>پروتئین</th><th>کربو</th><th>فیبر</th><th>الکل قندی</th><th>کربوهیدرات خالص</th><th>چربی</th><th>یادداشت</th><th></th></tr></thead>
            <tbody><tr><td><input></td><td><input></td><td><select><option>ناهار</option></select></td><td><input></td><td><input></td><td><input></td><td><input></td><td><input></td><td>—</td><td><input></td><td><input></td><td><button>×</button></td></tr></tbody>
          </table>
        </div>
      </section>
    </body>
  `);
  await addStyles(page, STYLES);

  for (const width of [320, 440, 760, 970]) {
    await page.setViewportSize({ width, height: 900 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth
    );
    expect(overflow).toBeLessThanOrEqual(1);
  }
});

test("nutrition plan net carbohydrate totals stay unknown until every value is entered", async ({ page }) => {
  await page.setContent(`
    <section data-nutrition-plan-editor>
      <form data-plan-form></form>
      <table><tbody data-plan-rows>
        <tr class="nutrition-plan-row"><td><input data-macro="carbs" value="8"><input data-macro="fiber" value="2"><input data-macro="sugar-alcohols" value="1"></td><td data-row-net-carbs></td></tr>
        <tr class="nutrition-plan-row"><td><input data-macro="carbs" value="3"><input data-macro="fiber" value=""><input data-macro="sugar-alcohols" value=""></td><td data-row-net-carbs></td></tr>
      </tbody></table>
      <span data-total-fiber></span><span data-total-sugar-alcohols></span><span data-total-net-carbs></span>
    </section>
  `);
  await page.addScriptTag({
    content: fs.readFileSync(path.join(projectRoot, "assets/js/nutrition-plan-editor.js"), "utf8"),
  });
  await page.evaluate(() => document.dispatchEvent(new Event("DOMContentLoaded")));
  expect(await page.locator("[data-row-net-carbs]").nth(0).textContent()).toBe("5");
  expect(await page.locator("[data-row-net-carbs]").nth(1).textContent()).toBe("—");
  expect(await page.locator("[data-total-net-carbs]").textContent()).toBe("—");

  await page.locator('[data-macro="fiber"]').nth(1).fill("0");
  await page.locator('[data-macro="sugar-alcohols"]').nth(1).fill("0");
  expect(await page.locator("[data-total-net-carbs]").textContent()).toBe("8");
});
