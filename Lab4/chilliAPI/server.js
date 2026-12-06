// server.js
const express = require('express')
const app = express()

app.use(express.json())

app.use((req, res, next) => {
  console.log(`${req.method} ${req.url}`)
  next()
})

/*
app.use('/chillies', (req, res, next) => {
  if (req.get('X-API-Key') !== 'chilli-secret') {
    console.log('guard reached')
    return res.status(401).json({ error: 'A valid X-API-Key header is required' })
  }
  next()
})
*/

let chillies = []
let nextId = 1

app.get('/chillies', (req, res) => {
  res.json(chillies)
})


app.get('/chillies/:id', (req, res) => {
  const chilli = chillies.find((c) => c.id === Number(req.params.id))
  if (!chilli) {
    return res.status(404).json({ error: `No chilli with id ${req.params.id} is available` })
  }
  res.json(chilli)
})

app.post('/chillies', (req, res) => {
  const { chName, chOrigin, chHeat } = req.body ?? {}
  if (!chName || !chOrigin || chHeat === undefined || chHeat === '') {
    return res.status(400).json({ error: 'chName, chOrigin and chHeat are required' })
  }
  const heat = Number(chHeat)
  if (Number.isNaN(heat)) {
    return res.status(400).json({ error: 'chHeat must be a number' })
  }
  const chilli = { id: nextId++, chName, chOrigin, chHeat: heat }
  chillies.push(chilli)
  res.status(201).location(`/chillies/${chilli.id}`).json(chilli)
})

app.put('/chillies/:id', (req, res) => {
  const chilli = chillies.find((c) => c.id === Number(req.params.id))
  if (!chilli) {
    return res.status(404).json({ error: `No chilli with id ${req.params.id} is available` })
  }
  const { chName, chOrigin, chHeat } = req.body ?? {}
  if (!chName || !chOrigin || chHeat === undefined || chHeat === '') {
    return res.status(400).json({ error: 'chName, chOrigin and chHeat are required' })
  }
  const heat = Number(chHeat)
  if (Number.isNaN(heat)) {
    return res.status(400).json({ error: 'chHeat must be a number' })
  }
  Object.assign(chilli, { chName, chOrigin, chHeat: heat })
  res.json(chilli)
})

app.delete('/chillies/:id', (req, res) => {
  chillies = chillies.filter((c) => c.id !== Number(req.params.id))
  res.status(204).end()
})

app.get('/healthz', (req, res) => {
  res.status(200).json({ status: 'ok', uptime: process.uptime() })
})

app.use((req, res) => {
  res.status(404).json({ error: `No resource lives at ${req.method} ${req.url}` })
})

const server = app.listen(3001, () => console.log('Chilli service listening on port 3001'))

function shutdown() {
  console.log('Shutdown signal received, finishing in-flight requests')
  server.close(() => {
    console.log('All connections closed, exiting')
    process.exit(0)
  })
}

process.on('SIGTERM', shutdown)
process.on('SIGINT', shutdown)
