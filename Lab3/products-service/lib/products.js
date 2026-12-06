// lib/products.js
export const products = [
  { id: 1, name: 'TV', description: 'Best TV', price: 499.99 },
  { id: 2, name: 'Phone', description: 'Best phone', price: 999.99 },
  { id: 3, name: 'Chromecast', description: 'Best streaming stick', price: 35.99 },
  { id: 4, name: 'Glasses', description: 'Best glasses', price: 150.0 }
]

let nextId = 5

export function getAllProducts() {
  return products
}

export function getProductById(id) {
  return products.find((product) => product.id === Number(id))
}

export function createProduct(data) {
  const product = {
    id: nextId++,
    name: data.name,
    description: data.description || '',
    price: data.price
  }
  products.push(product)
  return product
}

export function updateProduct(id, data) {
  const product = getProductById(id)
  if (!product) {
    return null
  }
  product.name = data.name
  product.description = data.description || ''
  product.price = data.price
  return product
}

export function deleteProduct(id) {
  const index = products.findIndex((product) => product.id === Number(id))
  if (index !== -1) {
    products.splice(index, 1)
  }
}