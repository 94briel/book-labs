// app/api/products/[id]/route.js
import { NextResponse } from 'next/server'
import { getProductById, updateProduct, deleteProduct } from '@/lib/products'

export async function GET(request, { params }) {
  const { id } = await params
  const product = getProductById(id)

  if (!product) {
    return NextResponse.json(
      { error: `No product with id ${id} is available` },
      { status: 404 }
    )
  }

  return NextResponse.json(product)
}

export async function PUT(request, { params }) {
  const { id } = await params

  if (!getProductById(id)) {
    return NextResponse.json(
      { error: `No product with id ${id} is available` },
      { status: 404 }
    )
  }

  let data
  try {
    data = await request.json()
  } catch (error) {
    return NextResponse.json(
      { error: 'Request body is not valid JSON' },
      { status: 400 }
    )
  }

  if (!data.name || data.price === undefined) {
    return NextResponse.json(
      { error: 'name and price are required' },
      { status: 400 }
    )
  }

  return NextResponse.json(updateProduct(id, data))
}

export async function DELETE(request, { params }) {
  const { id } = await params
  deleteProduct(id)
  return new NextResponse(null, { status: 204 })
}
