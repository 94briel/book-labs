const http = require('http')

const PORT = process.env.PORT || 5000

const todos = require('./data/todos')
const getRequestData = require('./utils')

let nextId = 5

const server = http.createServer(async (request, response) => {
  if (request.url === '/api/todos' && request.method === 'GET') {
    response.writeHead(200, { 'content-type': 'application/json' })
    response.end(JSON.stringify(todos))
  }

  else if (request.url === '/api/todos' && request.method === 'POST') {
    const requestBody = await getRequestData(request)

    let data
    try {
      data = JSON.parse(requestBody)
    } catch (error) {
      response.writeHead(400, { 'content-type': 'application/json' })
      return response.end(JSON.stringify({ error: 'Request body is not valid JSON' }))
    }

    if (!data.title) {
      response.writeHead(400, { 'content-type': 'application/json' })
      return response.end(JSON.stringify({ error: 'title is required' }))
    }

    const task = {
      id: nextId++,
      title: data.title,
      description: data.description || '',
      completed: data.completed || false
    }
    todos.push(task)

    response.writeHead(201, {
      'content-type': 'application/json',
      'location': `/api/todos/${task.id}`
    })
    response.end(JSON.stringify(task))
  }

  else if (request.url.match(/\/api\/todos\/([0-9]+)/) && request.method === 'PUT') {
    const id = request.url.split('/')[3]
    const todo = todos.find((t) => t.id === parseInt(id))

    if (!todo) {
      response.writeHead(404, { 'content-type': 'application/json' })
      return response.end(JSON.stringify({ error: `No todo with id ${id} is available` }))
    }

    const requestBody = await getRequestData(request)

    let data
    try {
      data = JSON.parse(requestBody)
    } catch (error) {
      response.writeHead(400, { 'content-type': 'application/json' })
      return response.end(JSON.stringify({ error: 'Request body is not valid JSON' }))
    }

    if (!data.title) {
      response.writeHead(400, { 'content-type': 'application/json' })
      return response.end(JSON.stringify({ error: 'title is required' }))
    }

    const updatedTask = {
      id: todo.id,
      title: data.title,
      description: data.description || '',
      completed: data.completed || false
    }
    const index = todos.indexOf(todo)
    todos[index] = updatedTask

    response.writeHead(200, { 'content-type': 'application/json' })
    response.end(JSON.stringify(updatedTask))
  }

  else if (request.url.match(/\/api\/todos\/([0-9]+)/) && request.method === 'DELETE') {
    const id = request.url.split('/')[3]
    const index = todos.findIndex((t) => t.id === parseInt(id))

    if (index !== -1) {
      todos.splice(index, 1)
    }

    response.writeHead(204)
    response.end()
  }

  else {
    response.writeHead(404, { 'content-type': 'application/json' })
    response.end(JSON.stringify({ error: 'Resource not found' }))
  }
})

server.listen(PORT, () => {
  console.log('Server is ready and running on port', PORT)
})

server.on('error', (error) => {
  if (error.code === 'EADDRINUSE') {
    console.log('Port already in use')
  }
})