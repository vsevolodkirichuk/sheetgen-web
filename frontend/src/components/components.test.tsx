import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DEFAULT_PARAMS } from '../domain/reference';
import { renderWithProviders } from '../test/utils';
import { DrawingForm } from './DrawingForm';
import { FileDrop } from './FileDrop';
import { Button } from './ui/Button';
import { StatusBadge } from './ui/StatusBadge';

describe('Button', () => {
  it('во время загрузки заблокирована и помечена aria-busy', () => {
    const onClick = vi.fn();
    render(
      <Button loading onClick={onClick}>
        Сохранить
      </Button>,
    );
    const button = screen.getByRole('button', { name: 'Сохранить' });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute('aria-busy', 'true');
  });
});

describe('StatusBadge', () => {
  it('показывает статус словами, а не только цветом', () => {
    render(<StatusBadge status="running" />);
    expect(screen.getByText('Строится')).toBeInTheDocument();
  });
});

describe('FileDrop', () => {
  it('передаёт выбранный файл и показывает ошибку под полем', async () => {
    const onChange = vi.fn();
    const { rerender } = render(<FileDrop file={null} onChange={onChange} />);
    const input = screen.getByLabelText('Выбрать файл');
    const file = new File(['x'], 'part.step');
    await userEvent.upload(input, file);
    expect(onChange).toHaveBeenCalledWith(file);

    rerender(<FileDrop file={file} onChange={onChange} error="Файл не подойдёт" />);
    expect(screen.getByText('part.step')).toBeInTheDocument();
    expect(screen.getByText('Файл не подойдёт')).toBeInTheDocument();
    expect(input).toHaveAttribute('aria-invalid', 'true');
  });

  it('принимает файл перетаскиванием', () => {
    const onChange = vi.fn();
    render(<FileDrop file={null} onChange={onChange} />);
    const file = new File(['x'], 'drop.stp');
    fireEvent.drop(screen.getByText('Перетащите модель сюда'), { dataTransfer: { files: [file] } });
    expect(onChange).toHaveBeenCalledWith(file);
  });
});

describe('DrawingForm', () => {
  const setup = (onSubmit = vi.fn()) =>
    renderWithProviders(
      <DrawingForm
        mode="create"
        initialParams={DEFAULT_PARAMS}
        submitting={false}
        serverError={null}
        submitLabel="Построить чертёж"
        onSubmit={onSubmit}
        onCancel={() => {}}
      />,
    );

  it('пустая форма не отправляется и показывает сводку ошибок', async () => {
    const onSubmit = vi.fn();
    setup(onSubmit);
    await userEvent.click(screen.getByRole('button', { name: 'Построить чертёж' }));
    const summary = await screen.findByRole('alert');
    expect(summary).toHaveTextContent('Выберите файл модели');
    expect(summary).toHaveTextContent('Укажите наименование');
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('деталь из примеров: подставляет наименование и ограничивает стандарты', async () => {
    const onSubmit = vi.fn();
    setup(onSubmit);
    await userEvent.click(screen.getByLabelText('Деталь из примеров'));
    // карточка втулки: лист есть только по ISO
    const bushing = await screen.findByLabelText(/Втулка.*ISO.*375/);
    await userEvent.click(bushing);
    expect(screen.getByLabelText('Наименование (обязательно)')).toHaveValue('Втулка');
    expect(screen.getByLabelText('ISO')).toBeChecked();
    expect(screen.getByLabelText('ГОСТ')).toBeDisabled();

    await userEvent.click(screen.getByRole('button', { name: 'Построить чертёж' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit.mock.calls[0][0]).toMatchObject({
      source: { kind: 'sample', sampleId: 's8_r904_1_56' },
      params: { standard: 'ISO', titleBlock: { name: 'Втулка' } },
    });
  });

  it('показывает ошибки полей, пришедшие с сервера', () => {
    renderWithProviders(
      <DrawingForm
        mode="edit"
        initialParams={{
          ...DEFAULT_PARAMS,
          titleBlock: { ...DEFAULT_PARAMS.titleBlock, name: 'Вал' },
        }}
        part={{ id: 'p', source: 'upload', filename: 'shaft.step', sizeBytes: 100, createdAt: '' }}
        submitting={false}
        serverError={{
          status: 422,
          code: 'validation',
          message: 'Проверьте поля',
          fieldErrors: { designation: 'Такое обозначение уже есть' },
        }}
        submitLabel="Сохранить"
        onSubmit={() => {}}
        onCancel={() => {}}
      />,
    );
    expect(screen.getByText('Такое обозначение уже есть')).toBeInTheDocument();
    expect(screen.getByText('shaft.step')).toBeInTheDocument();
  });
});
