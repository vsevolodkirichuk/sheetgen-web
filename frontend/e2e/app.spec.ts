import { expect, test } from '@playwright/test';

test('полный сквозной сценарий: регистрация, загрузка STEP, построение, редактирование, reload и удаление', async ({
  page,
}) => {
  await page.goto('./');
  await expect(page).toHaveURL(/\/app\/login$/);

  await page.getByLabel('Регистрация').click();
  await page.getByLabel('Имя (обязательно)').fill('Всеволод');
  await page.getByLabel('Email (обязательно)').fill(`e2e_${Date.now()}@example.com`);
  await page.getByLabel('Пароль (обязательно)').fill('secret123');
  await page.getByRole('button', { name: 'Создать аккаунт' }).click();

  await expect(page.getByRole('heading', { name: 'Мои чертежи' })).toBeVisible();
  await expect(page.getByText('Чертежей пока нет')).toBeVisible();

  await page.getByRole('link', { name: 'Загрузить модель' }).click();
  await expect(page.getByRole('heading', { name: 'Новый чертёж' })).toBeVisible();

  await page.setInputFiles('input[type="file"]', {
    name: 'flange_e2e.step',
    mimeType: 'application/octet-stream',
    buffer: Buffer.from('ISO-10303-21;HEADER;ENDSEC;DATA;ENDSEC;END-ISO-10303-21;'),
  });
  await page.getByLabel('Наименование (обязательно)').fill('Фланец приводной');
  await page.getByLabel('Обозначение').fill('SGW.09.001');
  await page.getByLabel('SVG').check();
  await page.getByRole('button', { name: 'Построить чертёж' }).click();

  await expect(page).toHaveURL(/\/app\/drawings\/drw_/);
  await expect(page.getByRole('heading', { level: 1, name: 'Фланец приводной' })).toBeVisible();
  await expect(page.getByText('Готово').first()).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole('button', { name: 'PDF' })).toBeEnabled();
  await expect(page.getByRole('button', { name: 'SVG' })).toBeEnabled();

  // Изменяем стандарт и материал — проверяем историю построений
  await page.getByRole('link', { name: 'Изменить параметры' }).click();
  await page.getByLabel('ISO').click();
  await page.getByLabel('Материал').selectOption('amg6');
  await page.getByRole('button', { name: 'Сохранить и перестроить' }).click();

  await expect(page.getByText('Готово').first()).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText('0,48 кг')).toBeVisible();
  await expect(page.locator('tbody tr')).toHaveCount(2);

  // Перезагрузка подтверждает сохранение в SQLite на сервере
  await page.reload();
  await expect(page.getByRole('heading', { level: 1, name: 'Фланец приводной' })).toBeVisible();
  await expect(page.locator('tbody tr')).toHaveCount(2);

  // Удаление через подтверждение в <dialog>
  await page.getByRole('button', { name: 'Удалить' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Удалить' }).click();
  await expect(page.getByText('Чертежей пока нет')).toBeVisible();
});

test('вход в демо-аккаунт, фильтрация, ошибка неверного пароля и страница «О проекте»', async ({
  page,
}) => {
  await page.goto('./about');
  await expect(page.getByText(/API онлайн/)).toBeVisible();

  await page.goto('./login');
  await page.getByLabel('Email (обязательно)').fill('demo@sheetgen.local');
  await page.getByLabel('Пароль (обязательно)').fill('wrongpass');
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page.getByRole('alert')).toContainText('Неверный email или пароль');

  await page.getByRole('button', { name: 'Подставить логин и пароль' }).click();
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page.getByText('3 чертежа', { exact: true })).toBeVisible();

  await page.getByRole('searchbox').fill('втулка');
  await expect(page.getByText('Найдено: 1 из 3')).toBeVisible();
  await page.getByRole('searchbox').fill('несуществующая');
  await expect(page.getByText('Ничего не найдено')).toBeVisible();
  await page.getByRole('button', { name: 'Сбросить фильтры' }).first().click();
  await expect(page.getByText('Показаны все 3 чертежа')).toBeVisible();
});
