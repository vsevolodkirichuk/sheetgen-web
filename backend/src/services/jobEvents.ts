import { EventEmitter } from 'node:events';
import type { Drawing } from '../domain/types.js';

export class JobEvents {
  private readonly emitter = new EventEmitter();

  constructor() {
    this.emitter.setMaxListeners(200);
  }

  publish(drawing: Drawing): void {
    this.emitter.emit(`drawing:${drawing.id}`, drawing);
  }

  subscribe(drawingId: string, listener: (drawing: Drawing) => void): () => void {
    const channel = `drawing:${drawingId}`;
    this.emitter.on(channel, listener);
    return () => this.emitter.off(channel, listener);
  }
}
