import type { Meta, StoryObj } from '@storybook/react';
import { Button } from './Button';

const meta: Meta<typeof Button> = {
  title: 'UI/Button',
  component: Button,
  args: {
    children: 'Построить чертёж',
    variant: 'primary',
    size: 'md',
    loading: false,
    disabled: false,
  },
};

export default meta;
type Story = StoryObj<typeof Button>;

export const Primary: Story = {};
export const Secondary: Story = { args: { variant: 'secondary', children: 'Изменить параметры' } };
export const Ghost: Story = { args: { variant: 'ghost', size: 'sm', children: 'Сбросить фильтры' } };
export const Danger: Story = { args: { variant: 'danger', children: 'Удалить' } };
export const Loading: Story = { args: { loading: true, children: 'Сохранение…' } };
export const Disabled: Story = { args: { disabled: true, children: 'PDF' } };
