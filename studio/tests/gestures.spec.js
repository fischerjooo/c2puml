import { expect, test } from "@playwright/test";

test.use({
  viewport: { width: 390, height: 844 },
  hasTouch: true,
  isMobile: true,
});

test("pinch follows both fingers, then resumes dragging with one", async ({
  page,
}) => {
  await page.goto("./?example=autosar");
  await expect(page.locator("#status")).toHaveText("Generated", {
    timeout: 35000,
  });
  const preview = page.locator("#preview");
  await expect(preview).toBeVisible();
  const fitted = await preview.boundingBox();
  await page.locator("#plus").tap();
  await expect
    .poll(async () => (await preview.boundingBox()).width)
    .toBeCloseTo(fitted.width * 1.2, 0);
  await page.locator("#fit").tap();
  await expect.poll(() => preview.boundingBox()).toEqual(fitted);
  const initial = await preview.boundingBox();
  const percent = await page.locator("#percent").innerText();
  const surface = await page.locator("#surface").boundingBox();
  const client = await page.context().newCDPSession(page);
  const touch = (type, ...touchPoints) =>
    client.send("Input.dispatchTouchEvent", { type, touchPoints });
  const point = (id, x, y) => ({
    id,
    x: Math.round(surface.x) + x,
    y: Math.round(surface.y) + y,
  });
  const check = (scale, x, y) =>
    expect
      .poll(() => preview.boundingBox())
      .toMatchObject({
        width: expect.closeTo(initial.width * scale, 0),
        x: expect.closeTo(x, 0),
        y: expect.closeTo(y, 0),
      });

  // Double the span while moving the off-center midpoint right and down.
  const anchor = point(0, 130, 170);
  const moved = point(0, 172, 202);
  const dx = initial.x - anchor.x;
  const dy = initial.y - anchor.y;
  await touch("touchStart", point(0, 90, 170), point(1, 170, 170));
  await touch("touchMove", point(0, 92, 202), point(1, 252, 202));
  await check(2, moved.x + 2 * dx, moved.y + 2 * dy);
  await expect(page.locator("#percent")).not.toHaveText(percent);
  expect(await page.evaluate(() => visualViewport.scale)).toBe(1);

  await touch("touchMove", point(0, 112, 202), point(1, 232, 202));
  const x = moved.x + 1.5 * dx;
  const y = moved.y + 1.5 * dy;
  await check(1.5, x, y);
  await touch("touchEnd", point(1, 232, 202));
  await check(1.5, x, y);
  await touch("touchMove", point(0, 135, 170));
  await touch("touchEnd");
  await check(1.5, x + 23, y - 32);

  // An interrupted pinch must leave no stale pointers in the next drag.
  await touch("touchStart", point(0, 90, 170), point(1, 170, 170));
  await touch("touchCancel");
  await touch("touchStart", point(0, 50, 180));
  await touch("touchMove", point(0, 70, 200));
  await touch("touchEnd");
  await check(1.5, x + 43, y - 12);
  // Chromium suppresses a tap immediately after a synthetic fling. The
  // touch buttons are covered above. Check the reset after panning as well.
  await page.locator("#fit").click();
  await check(1, initial.x, initial.y);
  await expect(page.locator("#percent")).toHaveText(percent);
});
