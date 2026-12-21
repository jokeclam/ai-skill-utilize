const express = require('express');
const app = express();
app.get('/', (req, res) => res.send('你好，npm！'));
app.listen(3000, () => console.log('http://localhost:3000'));
