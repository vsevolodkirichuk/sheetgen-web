import type { Meta, StoryObj } from '@storybook/react';
import { StatusBadge } from './StatusBadge';

const meta: Meta<typeof StatusBadge> = {
  title: 'UI/StatusBadge',
  component: StatusBadge,
};

export default meta;
type Story = StoryObj<typeof StatusBadge>;

export const AllStatuses: Story = {
  render: () => (
    <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
      <StatusBadge status="queued" />
      <StatusBadge status="running" />
      <StatusBadge status="ok" />
      <StatusBadge status="error" />
    </div>
  ),
};

export const Ready: Story = { args: { status: 'ok' } };
export const Failed: Story = { args: { status: 'error' } };
