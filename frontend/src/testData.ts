import type { Item } from './api'

// Sample items for tests.
export const basket: Item = {
  id: 1, url: 'https://www.tiktok.com/@a/video/1', platform: 'tiktok', title: null,
  thumbnail_url: null, item_name: 'Seagrass Basket', product_type: 'storage', colour: 'natural',
  material: 'seagrass', style: 'boho', brand: null, search_phrase: 'seagrass basket',
  country: 'SG', currency: 'SGD', price: null, shop_url: null, has_image: true,
  created_at: '2026-12-14T10:00:00',
}

export const lamp: Item = {
  ...basket, id: 2, item_name: 'Rattan Floor Lamp', product_type: 'lighting', brand: 'IKEA',
  price: '79.00', currency: 'SGD', shop_url: 'https://www.ikea.com/sg/en/p/lamp-1/',
}
