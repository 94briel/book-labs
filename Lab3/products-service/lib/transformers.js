// lib/transformers.js
export class ProductResource {
  constructor(product) {
    this.product = product
  }

  transform() {
    return {
      id: this.product.id,
      name: this.product.name
    }
  }

  static collection(products) {
    return products.map((product) => new ProductResource(product).transform())
  }
}

export class ProductCollection {
  constructor(products, metadata = {}) {
    this.products = products
    this.metadata = metadata
  }

  toResponse() {
    return {
      data: ProductResource.collection(this.products),
      meta: {
        total: this.products.length,
        store: 'Mega Store',
        ...this.metadata
      }
    }
  }
}
