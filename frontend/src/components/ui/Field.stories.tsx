import type { Meta, StoryObj } from '@storybook/react';
import { SelectField, TextField } from './Field';

const meta: Meta<typeof TextField> = {
  title: 'UI/Field',
  component: TextField,
  args: {
    label: 'Наименование',
    value: 'Фланец нажимной',
    onChange: () => {},
  },
};

export default meta;
type Story = StoryObj<typeof TextField>;

export const Default: Story = {
  args: {
    required: true,
    hint: 'Например: Фланец, Вал ведущий',
  },
};

export const WithError: Story = {
  args: {
    required: true,
    value: '',
    error: 'Укажите наименование детали — оно попадёт в основную надпись.',
  },
};

export const Select: Story = {
  render: () => (
    <SelectField
      label="Формат листа"
      value="A3"
      onChange={() => {}}
      options={[
        { value: 'auto', label: 'Авто: подобрать формат' },
        { value: 'A4', label: 'A4 (297 × 210)' },
        { value: 'A3', label: 'A3 (420 × 297)' },
        { value: 'A2', label: 'A2 (594 × 420)' },
      ]}
    />
  ),
};
