import type { Meta, StoryObj } from '@storybook/react';
import { Segmented } from './Segmented';

const meta: Meta<typeof Segmented<string>> = {
  title: 'UI/Segmented',
  component: Segmented,
};

export default meta;
type Story = StoryObj<typeof Segmented<string>>;

export const Default: Story = {
  render: () => (
    <Segmented
      legend="Стандарт"
      name="sb-standard"
      value="GOST"
      onChange={() => {}}
      hint="Первый угол проецирования, мм, основная надпись по ГОСТ 2.104"
      options={[
        { value: 'GOST', label: 'ГОСТ' },
        { value: 'ISO', label: 'ISO' },
        { value: 'ASME', label: 'ASME' },
      ]}
    />
  ),
};

export const WithDisabledOption: Story = {
  render: () => (
    <Segmented
      legend="Стандарт"
      name="sb-standard-disabled"
      value="ISO"
      onChange={() => {}}
      options={[
        { value: 'GOST', label: 'ГОСТ', disabled: true },
        { value: 'ISO', label: 'ISO' },
        { value: 'ASME', label: 'ASME', disabled: true },
      ]}
    />
  ),
};

export const WithError: Story = {
  render: () => (
    <Segmented
      legend="Стандарт"
      name="sb-standard-error"
      value="GOST"
      onChange={() => {}}
      error="Для этой детали доступен только стандарт ISO."
      options={[
        { value: 'GOST', label: 'ГОСТ' },
        { value: 'ISO', label: 'ISO' },
        { value: 'ASME', label: 'ASME' },
      ]}
    />
  ),
};
